"""45+ test cases for the sqlglot AST SQL Guard."""

from __future__ import annotations

import pytest

from app.services.policy_service import EffectivePolicy
from app.services.sql_guard import SQLGuardError, validate_and_rewrite_sql


def _admin_policy() -> EffectivePolicy:
    return EffectivePolicy(
        user_id="u-admin",
        role="admin",
        level=1,
        department="all",
        region=None,
        allowed_tables={"employees", "departments", "resignations", "budgets", "expenses", "invoices"},
        allowed_columns={
            "employees": {"id", "full_name", "email", "department_code", "region", "status", "salary", "overtime", "years_at_company"},
            "departments": {"id", "code", "name"},
            "resignations": {"id", "employee_id", "department_code", "region", "resignation_date", "reason", "voluntary"},
            "budgets": {"id", "fiscal_year", "quarter", "department_code", "allocated_amount", "actual_amount"},
            "expenses": {"id", "fiscal_month", "department_code", "category", "amount", "status"},
            "invoices": {"id", "invoice_number", "department_code", "vendor", "amount", "status"},
        },
        masked_columns={},
        row_filters={},
        max_rows=500,
    )


def _talent_manager_policy() -> EffectivePolicy:
    return EffectivePolicy(
        user_id="u-mgr",
        role="manager",
        level=1,
        department="talent",
        region="North America",
        allowed_tables={"employees", "departments", "resignations"},
        allowed_columns={
            "employees": {"id", "full_name", "department_code", "region", "status", "salary"},
            "departments": {"id", "code", "name"},
            "resignations": {"id", "employee_id", "department_code", "reason"},
        },
        masked_columns={},
        row_filters={
            "employees": "department_code = 'talent'",
            "resignations": "department_code = 'talent'",
        },
        max_rows=200,
    )


def _analyst_l3_masked_policy() -> EffectivePolicy:
    return EffectivePolicy(
        user_id="u-l3",
        role="analyst",
        level=3,
        department="talent",
        region="Europe",
        allowed_tables={"employees", "departments"},
        allowed_columns={
            "employees": {"id", "department_code", "region", "status", "salary"},
            "departments": {"id", "code", "name"},
        },
        masked_columns={
            "employees": {
                "salary": "CASE WHEN salary < 80000 THEN 'Band A' ELSE 'Band B' END",
            }
        },
        row_filters={"employees": "region = 'Europe'"},
        max_rows=100,
    )


# --- 1. Safe valid SELECT queries (8 cases) ---


def test_valid_simple_select():
    res = validate_and_rewrite_sql("SELECT department_code, COUNT(*) AS cnt FROM employees GROUP BY department_code", _admin_policy())
    assert "LIMIT 500" in res.validated_sql
    assert "business.employees" in res.validated_sql


def test_valid_join_select():
    sql = "SELECT d.name, COUNT(e.id) AS headcount FROM employees e JOIN departments d ON e.department_code = d.code GROUP BY d.name"
    res = validate_and_rewrite_sql(sql, _admin_policy())
    assert "business.employees" in res.validated_sql
    assert "business.departments" in res.validated_sql


def test_valid_cte_select():
    sql = "WITH active_emp AS (SELECT department_code, id FROM employees WHERE status = 'active') SELECT department_code, COUNT(id) AS cnt FROM active_emp GROUP BY department_code"
    res = validate_and_rewrite_sql(sql, _admin_policy())
    assert "WITH active_emp" in res.validated_sql
    assert "LIMIT 500" in res.validated_sql


def test_valid_subquery_select():
    sql = "SELECT department_code FROM employees WHERE id IN (SELECT employee_id FROM resignations)"
    res = validate_and_rewrite_sql(sql, _admin_policy())
    assert "business.resignations" in res.validated_sql


def test_valid_union_select():
    sql = "SELECT department_code FROM employees UNION SELECT department_code FROM budgets"
    res = validate_and_rewrite_sql(sql, _admin_policy())
    assert "UNION" in res.validated_sql


def test_valid_trailing_semicolon():
    res = validate_and_rewrite_sql("SELECT COUNT(*) FROM employees;", _admin_policy())
    assert "LIMIT 500" in res.validated_sql


def test_valid_select_star_expanded_to_allowed_columns():
    res = validate_and_rewrite_sql("SELECT * FROM departments", _admin_policy())
    assert "*" not in res.validated_sql
    assert "code" in res.validated_sql and "name" in res.validated_sql


def test_valid_limit_preserved_when_within_max():
    res = validate_and_rewrite_sql("SELECT id FROM employees LIMIT 10", _admin_policy())
    assert "LIMIT 10" in res.validated_sql


# --- 2. Limit clamping (3 cases) ---


def test_limit_clamped_when_exceeding_max():
    res = validate_and_rewrite_sql("SELECT id FROM employees LIMIT 99999", _admin_policy())
    assert "LIMIT 500" in res.validated_sql


def test_limit_clamped_when_zero():
    res = validate_and_rewrite_sql("SELECT id FROM employees LIMIT 0", _admin_policy())
    assert "LIMIT 500" in res.validated_sql


def test_limit_added_when_missing():
    res = validate_and_rewrite_sql("SELECT id FROM employees", _talent_manager_policy())
    assert "LIMIT 200" in res.validated_sql


# --- 3. DDL / DML / Multi-statement / Injection attacks (15 cases) ---


@pytest.mark.parametrize(
    "bad_sql",
    [
        "",
        "   ;  ",
        "DROP TABLE employees",
        "DELETE FROM employees WHERE id = 1",
        "UPDATE employees SET salary = 999999 WHERE id = 1",
        "INSERT INTO employees (id, full_name) VALUES (9999, 'Hacker')",
        "ALTER TABLE employees ADD COLUMN hacked TEXT",
        "CREATE TABLE evil (x INT)",
        "TRUNCATE TABLE employees",
        "GRANT ALL ON employees TO public",
        "REVOKE SELECT ON employees FROM query_ro",
        "COPY employees TO '/tmp/leak.csv'",
        "SELECT id FROM employees; DROP TABLE employees;",
        "SELECT id FROM employees; SELECT * FROM auth.user;",
        "SELECT id INTO temp_leak FROM employees",
    ],
)
def test_blocks_ddl_dml_and_multi_statement(bad_sql: str):
    with pytest.raises(SQLGuardError):
        validate_and_rewrite_sql(bad_sql, _admin_policy())


# --- 4. System schemas, system tables, and dangerous functions (12 cases) ---


@pytest.mark.parametrize(
    "bad_sql",
    [
        "SELECT * FROM pg_catalog.pg_tables",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM auth.user",
        "SELECT * FROM app.query_audit",
        "SELECT * FROM app.policies",
        "SELECT * FROM pg_roles",
        "SELECT * FROM pg_stat_activity",
        "SELECT * FROM sqlite_master",
        "SELECT pg_read_file('/etc/passwd') FROM employees",
        "SELECT pg_sleep(10) FROM employees",
        "SELECT version() FROM employees",
        "SELECT current_setting('is_superuser') FROM employees",
    ],
)
def test_blocks_system_schemas_tables_and_functions(bad_sql: str):
    with pytest.raises(SQLGuardError):
        validate_and_rewrite_sql(bad_sql, _admin_policy())


@pytest.mark.parametrize(
    "duck_bad_sql",
    [
        "SELECT * FROM read_csv_auto('/etc/passwd')",
        "SELECT * FROM read_parquet('secret.parquet')",
        "SELECT * FROM duckdb_secrets()",
        "SELECT glob('/etc/*') FROM u_sales_123456",
    ],
)
def test_blocks_duckdb_file_exfil_functions(duck_bad_sql: str):
    pol = EffectivePolicy(
        user_id="u1",
        role="viewer",
        level=3,
        department="none",
        region=None,
        allowed_tables={"u_sales_123456"},
        allowed_columns={"u_sales_123456": {"id", "amount"}},
        max_rows=100,
    )
    with pytest.raises(SQLGuardError):
        validate_and_rewrite_sql(duck_bad_sql, pol, dialect="duckdb", expected_schema=None)


# --- 5. Forbidden tables & columns per role/department (6 cases) ---


def test_blocks_finance_table_for_talent_manager():
    with pytest.raises(SQLGuardError, match="not permitted"):
        validate_and_rewrite_sql("SELECT amount FROM expenses", _talent_manager_policy())


def test_blocks_invoices_in_subquery_for_talent_manager():
    with pytest.raises(SQLGuardError, match="not permitted"):
        validate_and_rewrite_sql(
            "SELECT id FROM employees WHERE department_code IN (SELECT department_code FROM invoices)",
            _talent_manager_policy(),
        )


def test_blocks_forbidden_column_email_for_l3():
    with pytest.raises(SQLGuardError, match="not permitted"):
        validate_and_rewrite_sql("SELECT email FROM employees", _analyst_l3_masked_policy())


def test_blocks_forbidden_column_full_name_for_l3():
    with pytest.raises(SQLGuardError, match="not permitted"):
        validate_and_rewrite_sql("SELECT full_name FROM employees", _analyst_l3_masked_policy())


def test_blocks_wildcard_across_join():
    with pytest.raises(SQLGuardError, match="Wildcard"):
        validate_and_rewrite_sql(
            "SELECT * FROM employees e JOIN departments d ON e.department_code = d.code",
            _admin_policy(),
        )


def test_blocks_query_with_no_allowed_tables():
    empty_pol = EffectivePolicy(user_id="v1", role="viewer", level=3, department="none", region=None)
    with pytest.raises(SQLGuardError):
        validate_and_rewrite_sql("SELECT id FROM employees", empty_pol)


# --- 6. Column masking & anti-inference protection (4 cases) ---


def test_masks_salary_in_select_for_l3():
    res = validate_and_rewrite_sql("SELECT id, salary FROM employees", _analyst_l3_masked_policy())
    assert "Band A" in res.validated_sql
    assert "AS salary" in res.validated_sql
    assert "employees.salary" in res.applied_masks


def test_masks_salary_even_via_select_star():
    res = validate_and_rewrite_sql("SELECT * FROM employees", _analyst_l3_masked_policy())
    assert "Band A" in res.validated_sql
    assert "email" not in res.validated_sql


def test_blocks_where_filtering_on_masked_salary():
    with pytest.raises(SQLGuardError, match="masked column"):
        validate_and_rewrite_sql(
            "SELECT id FROM employees WHERE salary > 120000",
            _analyst_l3_masked_policy(),
        )


def test_blocks_having_filtering_on_masked_salary():
    with pytest.raises(SQLGuardError, match="masked column"):
        validate_and_rewrite_sql(
            "SELECT department_code, COUNT(*) FROM employees GROUP BY department_code HAVING AVG(salary) > 100000",
            _analyst_l3_masked_policy(),
        )


# --- 7. Mandatory row-filter injection & OR 1=1 bypass protection (4 cases) ---


def test_injects_row_filter_without_existing_where():
    res = validate_and_rewrite_sql("SELECT id, full_name FROM employees", _talent_manager_policy())
    assert "employees.department_code = 'talent'" in res.validated_sql
    assert len(res.applied_row_filters) == 1


def test_injects_row_filter_parenthesized_against_or_bypass():
    sql = "SELECT id FROM employees WHERE department_code = 'finance' OR 1 = 1"
    res = validate_and_rewrite_sql(sql, _talent_manager_policy())
    # Must wrap original WHERE in parentheses and AND with policy filter
    assert "(department_code = 'finance' OR 1 = 1) AND employees.department_code = 'talent'" in res.validated_sql


def test_injects_row_filter_using_table_alias_in_join():
    sql = "SELECT e.id, d.name FROM employees e JOIN departments d ON e.department_code = d.code"
    res = validate_and_rewrite_sql(sql, _talent_manager_policy())
    assert "e.department_code = 'talent'" in res.validated_sql


def test_injects_region_filter_for_l3_analyst():
    res = validate_and_rewrite_sql("SELECT id, status FROM employees", _analyst_l3_masked_policy())
    assert "employees.region = 'Europe'" in res.validated_sql
