"""Deterministic SQL Guard powered by sqlglot AST analysis.

Enforces governance policies in code after LLM SQL generation:
  - Single SELECT statement only (no DDL/DML/multi-statement/INTO)
  - Blocks system schemas, system tables, and dangerous functions
  - Strict table & column allowlist
  - Column masking replacement + anti-inference protection in WHERE/HAVING
  - Mandatory row-filter injection (parenthesized so OR cannot bypass)
  - Mandatory LIMIT clamping
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp

from app.services.policy_service import EffectivePolicy

FORBIDDEN_SCHEMAS = {
    "pg_catalog",
    "information_schema",
    "pg_toast",
    "auth",
    "app",
    "sys",
    "mysql",
    "performance_schema",
}

FORBIDDEN_TABLES = {
    "pg_tables",
    "pg_roles",
    "pg_user",
    "pg_shadow",
    "pg_authid",
    "pg_stat_activity",
    "pg_class",
    "pg_namespace",
    "sqlite_master",
    "sqlite_schema",
    "sqlite_temp_master",
    "duckdb_tables",
    "duckdb_settings",
    "duckdb_secrets",
    "duckdb_extensions",
}

FORBIDDEN_FUNCTIONS = {
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_stat_file",
    "pg_sleep",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "pg_reload_conf",
    "dblink",
    "dblink_exec",
    "dblink_connect",
    "lo_import",
    "lo_export",
    "current_setting",
    "set_config",
    "inet_server_addr",
    "version",
    "current_version",
    "currentversion",
    "current_user",
    "current_database",
    "read_csv",
    "read_csv_auto",
    "read_parquet",
    "read_json",
    "read_json_auto",
    "read_text",
    "read_blob",
    "glob",
    "http_get",
    "load_extension",
    "install_extension",
    "pragma_database_list",
    "query_table",
    "system",
    "shell",
}

FORBIDDEN_STATEMENT_TYPES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Alter,
    exp.Create,
    exp.TruncateTable,
    exp.Grant,
    exp.Revoke,
    exp.Command,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.Copy,
    exp.Merge,
    exp.Pragma,
    exp.Attach,
    exp.Detach,
    exp.Set,
    exp.Use,
    exp.LoadData,
)


class SQLGuardError(Exception):
    """Raised whenever a query violates security or access-control policy."""


@dataclass
class GuardResult:
    validated_sql: str
    referenced_tables: list[str]
    applied_row_filters: list[str]
    applied_masks: list[str]


def _dialect_name(dialect: str) -> str:
    if dialect == "postgresql":
        return "postgres"
    return dialect


def _collect_cte_names(tree: exp.Expression) -> set[str]:
    return {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE) if cte.alias_or_name}


def _collect_select_aliases(select_node: exp.Select) -> set[str]:
    aliases: set[str] = set()
    for proj in select_node.expressions:
        if isinstance(proj, exp.Alias) and proj.alias:
            aliases.add(proj.alias.lower())
    return aliases


def _check_statement_safety(tree: exp.Expression) -> None:
    if not isinstance(tree, (exp.Select, exp.Union)):
        raise SQLGuardError(f"Only SELECT statements are permitted (got {type(tree).__name__}).")

    for forbidden_type in FORBIDDEN_STATEMENT_TYPES:
        if tree.find(forbidden_type) is not None:
            raise SQLGuardError(f"Forbidden SQL operation detected: {forbidden_type.__name__}.")

    for sel in tree.find_all(exp.Select):
        if sel.args.get("into") is not None:
            raise SQLGuardError("SELECT INTO is not permitted.")

    # Check function calls (Anonymous and standard Func subclasses)
    for func_node in tree.find_all(exp.Func):
        fname = (func_node.sql_name() or "").lower()
        cls_name = type(func_node).__name__.lower()
        if (
            fname in FORBIDDEN_FUNCTIONS
            or cls_name in FORBIDDEN_FUNCTIONS
            or fname.startswith("pg_")
            or fname.startswith("duckdb_")
        ):
            raise SQLGuardError(f"Forbidden SQL function detected: {fname or cls_name}.")

    for anon in tree.find_all(exp.Anonymous):
        fname = (anon.name or "").lower()
        if fname in FORBIDDEN_FUNCTIONS or fname.startswith("pg_") or fname.startswith("duckdb_"):
            raise SQLGuardError(f"Forbidden SQL function detected: {fname}.")


def _check_and_collect_tables(
    tree: exp.Expression,
    allowed_tables: set[str],
    cte_names: set[str],
    expected_schema: str | None,
) -> tuple[list[str], dict[str, str]]:
    """Verify every real table is allowlisted and return (tables, alias_to_table)."""
    referenced: list[str] = []
    alias_to_table: dict[str, str] = {}

    for tbl in tree.find_all(exp.Table):
        schema_name = (tbl.db or "").lower()
        table_name = (tbl.name or "").lower()

        if not table_name:
            continue

        if schema_name in FORBIDDEN_SCHEMAS:
            raise SQLGuardError(f"Access to schema '{schema_name}' is forbidden.")

        if expected_schema and schema_name and schema_name != expected_schema:
            raise SQLGuardError(f"Access to schema '{schema_name}' is not permitted.")

        if table_name in FORBIDDEN_TABLES or table_name.startswith("pg_") or table_name.startswith("sqlite_"):
            raise SQLGuardError(f"Access to system table '{table_name}' is forbidden.")

        if table_name in cte_names:
            alias = (tbl.alias or table_name).lower()
            alias_to_table[alias] = table_name
            continue

        if table_name not in allowed_tables:
            raise SQLGuardError(f"Table '{table_name}' is not permitted by your access policy.")

        if table_name not in referenced:
            referenced.append(table_name)

        alias = (tbl.alias or table_name).lower()
        alias_to_table[alias] = table_name
        alias_to_table[table_name] = table_name

        # Normalize schema qualification for Postgres execution
        if expected_schema and not tbl.db:
            tbl.set("db", exp.to_identifier(expected_schema))

    if not referenced and not cte_names:
        raise SQLGuardError("Query must reference at least one permitted table.")

    return referenced, alias_to_table


def _expand_or_reject_stars(
    tree: exp.Expression,
    alias_to_table: dict[str, str],
    allowed_columns: dict[str, set[str]],
    cte_names: set[str],
) -> None:
    """Replace SELECT * with explicit allowed columns; allow COUNT(*)."""
    for sel in tree.find_all(exp.Select):
        new_exprs: list[exp.Expression] = []
        changed = False
        local_tables: list[tuple[str, str]] = []  # (alias, real_table)
        for tbl in sel.find_all(exp.Table):
            # Only direct tables of this select (skip nested subqueries)
            if tbl.find_ancestor(exp.Select) is sel:
                tname = (tbl.name or "").lower()
                alias = (tbl.alias or tname).lower()
                if tname not in cte_names:
                    local_tables.append((alias, tname))

        for proj in sel.expressions:
            if isinstance(proj, exp.Star):
                if len(local_tables) != 1:
                    raise SQLGuardError("Wildcard SELECT * is not allowed across multiple tables; specify columns explicitly.")
                alias, tname = local_tables[0]
                cols = sorted(allowed_columns.get(tname, set()))
                if not cols:
                    raise SQLGuardError(f"No permitted columns available for table '{tname}'.")
                for c in cols:
                    new_exprs.append(exp.column(c, table=alias))
                changed = True
            elif isinstance(proj, exp.Column) and isinstance(proj.this, exp.Star):
                qual = (proj.table or "").lower()
                tname = alias_to_table.get(qual, qual)
                if tname in cte_names:
                    new_exprs.append(proj)
                    continue
                cols = sorted(allowed_columns.get(tname, set()))
                if not cols:
                    raise SQLGuardError(f"No permitted columns available for table '{tname}'.")
                for c in cols:
                    new_exprs.append(exp.column(c, table=qual or tname))
                changed = True
            else:
                new_exprs.append(proj)

        if changed:
            sel.set("expressions", new_exprs)

    # Ensure no rogue Star outside COUNT(*)
    for star in tree.find_all(exp.Star):
        parent = star.parent
        if not isinstance(parent, exp.Count):
            # Allow star inside CTE select if referencing CTE, otherwise block
            if isinstance(parent, exp.Column) and (parent.table or "").lower() in cte_names:
                continue
            raise SQLGuardError("Wildcard '*' is only allowed inside COUNT(*).")


def _validate_columns_and_apply_masks(
    tree: exp.Expression,
    referenced_tables: list[str],
    alias_to_table: dict[str, str],
    allowed_columns: dict[str, set[str]],
    masked_columns: dict[str, dict[str, str]],
    cte_names: set[str],
    dialect: str,
) -> list[str]:
    applied_masks: list[str] = []
    all_select_aliases: set[str] = set()
    for sel in tree.find_all(exp.Select):
        all_select_aliases.update(_collect_select_aliases(sel))

    union_allowed: set[str] = set()
    for t in referenced_tables:
        union_allowed.update(allowed_columns.get(t, set()))

    # Collect columns to inspect (snapshot list since we may mutate AST)
    columns = list(tree.find_all(exp.Column))
    for col in columns:
        if isinstance(col.this, exp.Star):
            continue
        col_name = (col.name or "").lower()
        if not col_name:
            continue
        qual = (col.table or "").lower()

        if qual:
            target_table = alias_to_table.get(qual)
            if target_table is None:
                raise SQLGuardError(f"Unknown table or alias '{qual}' for column '{col_name}'.")
            if target_table in cte_names:
                continue
            if col_name not in allowed_columns.get(target_table, set()):
                raise SQLGuardError(
                    f"Column '{col_name}' on table '{target_table}' is not permitted by your access policy."
                )
            resolved_table = target_table
        else:
            # Unqualified column: could be a SELECT alias in GROUP BY/ORDER BY or a CTE column
            if col_name in all_select_aliases and (
                col.find_ancestor(exp.Order) is not None
                or col.find_ancestor(exp.Group) is not None
                or col.find_ancestor(exp.Having) is not None
            ):
                continue
            if cte_names and not referenced_tables:
                continue
            if col_name not in union_allowed:
                # If CTEs exist and column might come from a CTE, allow only if select references CTE
                sel_anc = col.find_ancestor(exp.Select)
                if sel_anc is not None:
                    local_tbl_names = {
                        (t.name or "").lower()
                        for t in sel_anc.find_all(exp.Table)
                        if t.find_ancestor(exp.Select) is sel_anc
                    }
                    if local_tbl_names & cte_names:
                        continue
                raise SQLGuardError(f"Column '{col_name}' is not permitted by your access policy.")
            # Resolve which referenced table owns this column
            owners = [t for t in referenced_tables if col_name in allowed_columns.get(t, set())]
            resolved_table = owners[0] if len(owners) == 1 else (owners[0] if owners else "")

        # Check if this column is masked
        mask_expr_sql = masked_columns.get(resolved_table, {}).get(col_name)
        if mask_expr_sql is not None:
            # Block filtering/sorting directly on raw masked columns to prevent value inference
            if col.find_ancestor(exp.Where) is not None or col.find_ancestor(exp.Having) is not None:
                raise SQLGuardError(
                    f"Filtering on masked column '{resolved_table}.{col_name}' is blocked by policy."
                )
            # Replace column with masked SQL expression
            mask_ast = sqlglot.parse_one(mask_expr_sql, read=_dialect_name(dialect))
            # If the column had a table qualifier, qualify matching column refs inside the mask expression
            if qual:
                for inner_col in mask_ast.find_all(exp.Column):
                    if not inner_col.table and inner_col.name.lower() == col_name:
                        inner_col.set("table", exp.to_identifier(qual))

            parent = col.parent
            if isinstance(parent, exp.Select):
                # Direct projection without alias -> preserve original column name as alias
                replacement = exp.alias_(mask_ast, col_name)
                col.replace(replacement)
            else:
                col.replace(mask_ast)

            mask_tag = f"{resolved_table}.{col_name}"
            if mask_tag not in applied_masks:
                applied_masks.append(mask_tag)

    return applied_masks


def _inject_row_filters(
    tree: exp.Expression,
    row_filters: dict[str, str],
    cte_names: set[str],
    dialect: str,
) -> list[str]:
    applied: list[str] = []
    if not row_filters:
        return applied

    for sel in tree.find_all(exp.Select):
        direct_tables: list[tuple[str, str]] = []
        for tbl in sel.find_all(exp.Table):
            if tbl.find_ancestor(exp.Select) is sel:
                tname = (tbl.name or "").lower()
                if tname in cte_names:
                    continue
                alias = (tbl.alias or tname).lower()
                direct_tables.append((alias, tname))

        predicates: list[exp.Expression] = []
        for alias, tname in direct_tables:
            flt_sql = row_filters.get(tname)
            if not flt_sql:
                continue
            flt_ast = sqlglot.parse_one(flt_sql, read=_dialect_name(dialect))
            # Qualify column refs in the filter with the table's alias
            for inner_col in flt_ast.find_all(exp.Column):
                if not inner_col.table:
                    inner_col.set("table", exp.to_identifier(alias))
            predicates.append(flt_ast)
            tag = f"{tname}: {flt_sql}"
            if tag not in applied:
                applied.append(tag)

        if predicates:
            combined = predicates[0]
            for pred in predicates[1:]:
                combined = exp.and_(combined, pred)

            existing_where = sel.args.get("where")
            if existing_where is not None:
                # Wrap existing WHERE in parentheses so OR 1=1 cannot bypass the policy filter
                wrapped = exp.Paren(this=existing_where.this)
                sel.set("where", exp.Where(this=exp.and_(wrapped, combined)))
            else:
                sel.set("where", exp.Where(this=combined))

    return applied


def _enforce_limit(tree: exp.Expression, max_rows: int) -> None:
    limit_node = tree.args.get("limit")
    if limit_node is None:
        tree.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))
        return

    expr = limit_node.expression
    if isinstance(expr, exp.Literal) and expr.is_int:
        requested = int(expr.this)
        if requested <= 0 or requested > max_rows:
            limit_node.set("expression", exp.Literal.number(max_rows))
    else:
        limit_node.set("expression", exp.Literal.number(max_rows))


def validate_and_rewrite_sql(
    sql: str,
    policy: EffectivePolicy,
    *,
    dialect: str = "postgresql",
    expected_schema: str | None = "business",
) -> GuardResult:
    """Validate SQL against EffectivePolicy and return safe, rewritten SQL."""
    if not sql or not sql.strip():
        raise SQLGuardError("Empty SQL query.")

    raw = sql.strip().rstrip(";").strip()
    if not raw:
        raise SQLGuardError("Empty SQL query.")

    sg_dialect = _dialect_name(dialect)
    try:
        statements = [s for s in sqlglot.parse(raw, read=sg_dialect) if s is not None]
    except Exception as exc:
        raise SQLGuardError(f"Invalid SQL syntax: {exc}") from exc

    if len(statements) != 1:
        raise SQLGuardError("Multiple SQL statements are not permitted.")

    tree = statements[0]
    _check_statement_safety(tree)

    cte_names = _collect_cte_names(tree)
    referenced_tables, alias_to_table = _check_and_collect_tables(
        tree,
        allowed_tables=policy.allowed_tables,
        cte_names=cte_names,
        expected_schema=expected_schema,
    )

    _expand_or_reject_stars(tree, alias_to_table, policy.allowed_columns, cte_names)

    applied_masks = _validate_columns_and_apply_masks(
        tree,
        referenced_tables=referenced_tables,
        alias_to_table=alias_to_table,
        allowed_columns=policy.allowed_columns,
        masked_columns=policy.masked_columns,
        cte_names=cte_names,
        dialect=dialect,
    )

    applied_filters = _inject_row_filters(tree, policy.row_filters, cte_names, dialect)
    _enforce_limit(tree, policy.max_rows)

    validated_sql = tree.sql(dialect=sg_dialect)
    return GuardResult(
        validated_sql=validated_sql,
        referenced_tables=referenced_tables,
        applied_row_filters=applied_filters,
        applied_masks=applied_masks,
    )
