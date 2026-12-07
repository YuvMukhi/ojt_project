"""Unified Chat-with-Data Engine (CSV & Multi-Sheet Excel -> DuckDB + Groq NL2SQL).

Combines the dsa-aiml-text-to-insight pipeline:
  - Multi-file & multi-sheet Excel ingestion and profiling
  - Dual-layer INDEPENDENT vs RELATED session context tracking
  - Instant 0-token metadata/summary query handler
  - Structured entity & intent extraction
  - Relationship-graph + normalized overlap pre-LLM join validator
  - SELECT-only sqlglot safety validation + up to 2 automatic SQL repair attempts
  - Deterministic Recharts chart-spec builder
"""

from __future__ import annotations

import io
import json
import re
import time
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import duckdb
import pandas as pd
import sqlglot
from sqlglot import exp

from app.chat_with_data.context_manager import context_manager
from app.chat_with_data.intent_extractor import extract_query_entities
from app.chat_with_data.join_validator import deduplicate_columns, find_validated_joins
from app.chat_with_data.query_classifier import classify_query_context
from app.chat_with_data.summary_handler import handle_metadata_query
from app.config import get_settings
from app.llm_client import GroqClient

ALLOWED_EXTS = {".csv", ".xlsx", ".xls"}
FORBIDDEN_FUNCS = {
    "read_csv", "read_csv_auto", "read_parquet", "read_json", "read_text",
    "glob", "http_get", "load_extension", "install_extension", "duckdb_secrets",
}

SQL_SYSTEM_PROMPT = """You are an expert DuckDB SQL data analyst.
Generate ONE safe, read-only SELECT SQL query for DuckDB to answer the user's question using ONLY the provided tables and columns.
Return JSON ONLY: {"sql": "<SELECT query>", "explanation": "<1-2 sentence factual explanation>"}.
Rules:
1. Single SELECT statement only. Never generate INSERT, UPDATE, DELETE, DROP, CREATE, or PRAGMA.
2. Quote identifiers if needed, and use ONLY exact table and column names from the schema.
3. For joins, prefer the VALIDATED JOIN PATHS provided.
4. Keep queries clean and readable. Limit raw row listings to 200 rows unless aggregating."""


def _sanitize_ident(name: str, fallback: str = "col") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", str(name).strip().lower()).strip("_")
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"{fallback}_{cleaned}" if cleaned else fallback
    return cleaned[:56]


def _normalize_df_columns(df: pd.DataFrame) -> pd.DataFrame:
    seen: dict[str, int] = {}
    cols: list[str] = []
    for i, c in enumerate(df.columns):
        base = _sanitize_ident(str(c), fallback=f"col_{i}")
        if base in seen:
            seen[base] += 1
            base = f"{base}_{seen[base]}"
        else:
            seen[base] = 0
        cols.append(base)
    df = df.copy()
    df.columns = cols
    return df


def _profile_df(df: pd.DataFrame) -> dict[str, Any]:
    cols_info = []
    for c in df.columns:
        s = df[c]
        item: dict[str, Any] = {
            "name": c,
            "dtype": str(s.dtype),
            "null_count": int(s.isna().sum()),
            "distinct_count": int(s.nunique(dropna=True)),
            "sample_values": [
                None if pd.isna(v) else (v if isinstance(v, (int, float, bool)) else str(v)[:80])
                for v in s.dropna().head(3).tolist()
            ],
        }
        if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
            non_null = s.dropna()
            if len(non_null) > 0:
                item["min"] = round(float(non_null.min()), 4)
                item["max"] = round(float(non_null.max()), 4)
                item["mean"] = round(float(non_null.mean()), 4)
        cols_info.append(item)
    return {
        "row_count": int(len(df)),
        "column_count": int(len(df.columns)),
        "columns": cols_info,
    }


def _serialize(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if pd.isna(v):
        return None
    return v


def _validate_duckdb_select(sql: str, allowed_tables: set[str]) -> str:
    raw = sql.strip().rstrip(";").strip()
    if not raw:
        raise ValueError("Empty SQL generated.")
    stmts = [s for s in sqlglot.parse(raw, read="duckdb") if s is not None]
    if len(stmts) != 1:
        raise ValueError("Only a single SELECT statement is allowed.")
    tree = stmts[0]
    if not isinstance(tree, (exp.Select, exp.Union)):
        raise ValueError(f"Only SELECT statements are permitted (got {type(tree).__name__}).")
    for fn in tree.find_all(exp.Func):
        if (fn.sql_name() or "").lower() in FORBIDDEN_FUNCS:
            raise ValueError(f"Forbidden function: {fn.sql_name()}")
    for anon in tree.find_all(exp.Anonymous):
        if (anon.name or "").lower() in FORBIDDEN_FUNCS:
            raise ValueError(f"Forbidden function: {anon.name}")
    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE) if c.alias_or_name}
    for tbl in tree.find_all(exp.Table):
        tname = (tbl.name or "").lower()
        if tname and tname not in cte_names and tname not in allowed_tables:
            raise ValueError(f"Table '{tname}' is not among the uploaded datasets.")
    if tree.args.get("limit") is None:
        tree.set("limit", exp.Limit(expression=exp.Literal.number(500)))
    return tree.sql(dialect="duckdb")


def _build_chart_spec(question: str, columns: list[str], rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rows or not columns:
        return None
    def is_num(v: Any) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if len(rows) == 1 and len(columns) <= 2:
        nums = [c for c in columns if is_num(rows[0].get(c))]
        if nums:
            return {"type": "kpi", "title": question[:80], "x_key": None, "y_keys": nums, "data": rows[:1]}
        return None
    if len(rows) < 2 or len(columns) < 2:
        return None
    nums = [c for c in columns if is_num(rows[0].get(c))]
    cats = [c for c in columns if not is_num(rows[0].get(c))]
    if not nums:
        return None
    x_key = cats[0] if cats else columns[0]
    y_keys = [c for c in nums if c != x_key][:3]
    if not y_keys:
        return None
    if any(k in x_key.lower() for k in ("date", "month", "year", "quarter", "week")):
        ctype = "line"
    elif len(rows) <= 6 and len(y_keys) == 1 and any(k in question.lower() for k in ("share", "split", "breakdown", "distribution")):
        ctype = "pie"
    else:
        ctype = "bar"
    return {"type": ctype, "title": question[:80], "x_key": x_key, "y_keys": y_keys, "data": rows[:30]}


class DataWorkspaceEngine:
    """Manages uploaded datasets on local disk and runs Chat-with-Data queries."""

    def __init__(self, storage_dir: Path | None = None, llm: GroqClient | None = None) -> None:
        self.base_dir = (storage_dir or get_settings().storage_dir) / "datasets"
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.meta_file = self.base_dir / "registry.json"
        self.llm = llm or GroqClient()

    def _load_registry(self) -> list[dict[str, Any]]:
        if not self.meta_file.exists():
            return []
        try:
            return json.loads(self.meta_file.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _save_registry(self, items: list[dict[str, Any]]) -> None:
        self.meta_file.write_text(json.dumps(items, indent=2), encoding="utf-8")

    def list_files(self) -> list[dict[str, Any]]:
        return self._load_registry()

    def upload_file(self, filename: str, content: bytes) -> dict[str, Any]:
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXTS:
            raise ValueError("Unsupported file type. Upload .csv or .xlsx files.")
        if not content:
            raise ValueError("Uploaded file is empty.")

        file_id = str(uuid4())[:10]
        stored_path = self.base_dir / f"{file_id}{ext}"
        stored_path.write_bytes(content)

        stem = _sanitize_ident(Path(filename).stem, fallback="dataset")
        units: list[dict[str, Any]] = []

        if ext in (".xlsx", ".xls"):
            xls = pd.ExcelFile(io.BytesIO(content), engine="openpyxl")
            for idx, sheet in enumerate(xls.sheet_names):
                df = _normalize_df_columns(pd.read_excel(xls, sheet_name=sheet))
                tname = f"{stem}_{_sanitize_ident(sheet, fallback=f'sheet{idx+1}')}_{file_id[:4]}"[:56] if len(xls.sheet_names) > 1 else f"{stem}_{file_id[:4]}"[:56]
                units.append(
                    {
                        "file_id": file_id,
                        "filename": Path(filename).name,
                        "sheet_name": sheet,
                        "table_name": tname,
                        "profile": _profile_df(df),
                    }
                )
        else:
            df = _normalize_df_columns(pd.read_csv(io.BytesIO(content)))
            tname = f"{stem}_{file_id[:4]}"[:56]
            units.append(
                {
                    "file_id": file_id,
                    "filename": Path(filename).name,
                    "sheet_name": None,
                    "table_name": tname,
                    "profile": _profile_df(df),
                }
            )

        record = {
            "id": file_id,
            "filename": Path(filename).name,
            "size_bytes": len(content),
            "storage_path": str(stored_path),
            "sheet_count": len(units),
            "row_count": sum(u["profile"]["row_count"] for u in units),
            "units": units,
        }
        items = self._load_registry()
        items.insert(0, record)
        self._save_registry(items)
        return record

    def delete_file(self, file_id: str) -> None:
        items = self._load_registry()
        kept = []
        for it in items:
            if it["id"] == file_id:
                p = Path(it["storage_path"])
                if p.exists():
                    p.unlink()
            else:
                kept.append(it)
        self._save_registry(kept)

    def _load_dataframes_for_files(self, file_ids: list[str] | None) -> tuple[list[dict[str, Any]], dict[str, pd.DataFrame]]:
        items = self._load_registry()
        selected = [it for it in items if not file_ids or it["id"] in file_ids]
        units: list[dict[str, Any]] = []
        dfs: dict[str, pd.DataFrame] = {}

        for it in selected:
            p = Path(it["storage_path"])
            if not p.exists():
                continue
            ext = p.suffix.lower()
            raw = p.read_bytes()
            if ext in (".xlsx", ".xls"):
                xls = pd.ExcelFile(io.BytesIO(raw), engine="openpyxl")
                for u in it["units"]:
                    sheet = u.get("sheet_name") or xls.sheet_names[0]
                    dfs[u["table_name"]] = _normalize_df_columns(pd.read_excel(xls, sheet_name=sheet))
                    units.append(u)
            else:
                df = _normalize_df_columns(pd.read_csv(io.BytesIO(raw)))
                for u in it["units"]:
                    dfs[u["table_name"]] = df
                    units.append(u)
        return units, dfs

    def query(self, *, question: str, session_id: str = "default", file_ids: list[str] | None = None) -> dict[str, Any]:
        start = time.perf_counter()
        units, dfs = self._load_dataframes_for_files(file_ids)
        if not dfs:
            return {
                "status": "error",
                "answer": "No datasets loaded yet. Click the + button on the left of the query bar to upload a CSV or Excel file.",
                "columns": [],
                "rows": [],
                "row_count": 0,
                "context_mode": "INDEPENDENT",
                "join_paths": [],
                "latency_ms": int((time.perf_counter() - start) * 1000),
            }

        # 1. Dual-layer conversation context classification
        sess = context_manager.get_session(session_id)
        prior_history = sess.get_active_context_history()
        is_standalone, _ = classify_query_context(question, prior_history)
        classification = "INDEPENDENT" if is_standalone else "RELATED"
        sess.add_turn(question, classification)
        effective_history = [] if classification == "INDEPENDENT" else prior_history

        # 2. Instant deterministic summary/schema metadata handler (0 LLM tokens)
        meta_ans = handle_metadata_query(question, units)
        if meta_ans is not None:
            sess.update_last_turn(summary_text=meta_ans["answer"])
            return {
                "status": "ok",
                "answer": meta_ans["answer"],
                "sql": None,
                "columns": meta_ans["columns"],
                "rows": meta_ans["rows"],
                "row_count": len(meta_ans["rows"]),
                "chart_spec": None,
                "context_mode": classification,
                "join_paths": [],
                "latency_ms": int((time.perf_counter() - start) * 1000),
            }

        # 3. Entity extraction + Pre-LLM Relationship Graph Join Validation
        entities = extract_query_entities(question)
        joins = find_validated_joins(dfs) if len(dfs) >= 2 else []
        join_paths = [
            f"{j.left_table}.{j.left_column} = {j.right_table}.{j.right_column} ({j.overlap_count} matches)"
            for j in joins
        ]

        # Build schema prompt
        schema_lines = []
        for u in units:
            tname = u["table_name"]
            if tname not in dfs:
                continue
            cols = [
                f"  - {c['name']} ({c['dtype']}, distinct={c['distinct_count']}, samples={c['sample_values']})"
                for c in u["profile"]["columns"]
            ]
            label = f"{u['filename']}" + (f" [Sheet: {u['sheet_name']}]" if u.get("sheet_name") else "")
            schema_lines.append(f"Table {tname} (from {label}, {u['profile']['row_count']} rows):\n" + "\n".join(cols))

        prompt_parts = ["TABLES:\n" + "\n\n".join(schema_lines)]
        if join_paths:
            prompt_parts.append("VALIDATED JOIN PATHS:\n" + "\n".join(f"- {jp}" for jp in join_paths))
        if entities["attributes"] or entities["conditions"]:
            prompt_parts.append(f"DETECTED ENTITIES & INTENT: {json.dumps(entities)}")
        if effective_history:
            hist_text = "\n".join(
                f"Turn {i+1} User: {h['user_query']} | SQL: {h['sql']}"
                for i, h in enumerate(effective_history)
            )
            prompt_parts.append(f"FOLLOW-UP CONTEXT (preserve prior filters unless changed):\n{hist_text}")
        prompt_parts.append(f"USER QUESTION:\n{question}")

        gen = self.llm.generate_json(
            system_prompt=SQL_SYSTEM_PROMPT,
            user_prompt="\n\n".join(prompt_parts),
        )
        sql = str(gen.data.get("sql", "")).strip()
        explanation = str(gen.data.get("explanation", "")).strip()

        conn = duckdb.connect(database=":memory:")
        try:
            try:
                conn.execute("SET enable_external_access = false")
            except Exception:
                pass
            for tname, df in dfs.items():
                conn.register(tname, df)

            allowed_tables = {t.lower() for t in dfs.keys()}
            columns: list[str] = []
            rows: list[dict[str, Any]] = []
            validated_sql = ""
            last_err: str | None = None

            for attempt in range(3):
                try:
                    validated_sql = _validate_duckdb_select(sql, allowed_tables)
                    cur = conn.execute(validated_sql)
                    columns = deduplicate_columns([d[0] for d in cur.description])
                    rows = [{k: _serialize(v) for k, v in zip(columns, r)} for r in cur.fetchall()]
                    last_err = None
                    break
                except Exception as exc:
                    last_err = str(exc)
                    if attempt < 2:
                        rep = self.llm.generate_json(
                            system_prompt=SQL_SYSTEM_PROMPT,
                            user_prompt=(
                                "TABLES:\n" + "\n\n".join(schema_lines)
                                + f"\n\nQUESTION: {question}\nFAILED SQL: {sql}\nERROR: {last_err}\nFix the DuckDB SQL."
                            ),
                            use_lite=True,
                            use_cache=False,
                        )
                        sql = str(rep.data.get("sql", "")).strip() or sql
                        continue
                    break

            if last_err is not None:
                return {
                    "status": "error",
                    "answer": f"Could not execute query: {last_err}",
                    "sql": validated_sql or sql,
                    "columns": [],
                    "rows": [],
                    "row_count": 0,
                    "context_mode": classification,
                    "join_paths": join_paths,
                    "latency_ms": int((time.perf_counter() - start) * 1000),
                }

            chart_spec = _build_chart_spec(question, columns, rows)
            if len(rows) == 0:
                answer = f"{explanation} No matching rows found.".strip()
            elif len(rows) == 1:
                vals = ", ".join(f"{k}: {v}" for k, v in rows[0].items())
                answer = f"{explanation} Result: {vals}.".strip()
            else:
                top = ", ".join(f"{k}={v}" for k, v in list(rows[0].items())[:3])
                answer = f"{explanation} Returned {len(rows)} rows (top: {top}).".strip()

            sess.update_last_turn(sql=validated_sql, summary_text=answer)
            return {
                "status": "ok",
                "answer": answer,
                "sql": validated_sql,
                "columns": columns,
                "rows": rows,
                "row_count": len(rows),
                "chart_spec": chart_spec,
                "context_mode": classification,
                "join_paths": join_paths,
                "latency_ms": int((time.perf_counter() - start) * 1000),
            }
        finally:
            conn.close()
