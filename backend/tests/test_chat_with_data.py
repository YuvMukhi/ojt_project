import io
from pathlib import Path

import pandas as pd

from app.chat_with_data.engine import DataWorkspaceEngine
from app.chat_with_data.intent_extractor import extract_query_entities
from app.chat_with_data.join_validator import find_validated_joins
from app.chat_with_data.query_classifier import classify_query_context


def test_context_classifier_independent_vs_related():
    hist = [{"user_query": "Show revenue by region", "sql": "SELECT ...", "summary": "..."}]
    assert classify_query_context("Now filter by Europe", hist)[0] is False
    assert classify_query_context("Which of them are above 500?", hist)[0] is False
    assert classify_query_context("Show me all customers", hist)[0] is True


def test_entity_extractor():
    res = extract_query_entities("What is the average salary by dept where rating > 3?")
    assert "Salary" in res["attributes"]
    assert "Department" in res["attributes"]
    assert "average" in res["metrics"]


def test_multi_sheet_excel_and_instant_metadata_summary(tmp_path: Path):
    eng = DataWorkspaceEngine(storage_dir=tmp_path)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame({"emp_id": ["E1", "E2"], "dept": ["HR", "Eng"]}).to_excel(writer, sheet_name="Employees", index=False)
        pd.DataFrame({"StaffID": ["e1", "e2"], "salary": [80000, 120000]}).to_excel(writer, sheet_name="Payroll", index=False)

    rec = eng.upload_file("hr_workbook.xlsx", buf.getvalue())
    assert rec["sheet_count"] == 2
    assert rec["row_count"] == 4

    # Instant 0-token summary query
    out = eng.query(question="Summarize my uploaded dataset", session_id="t1")
    assert out["status"] == "ok"
    assert out["row_count"] == 4

    # Instant 0-token columns query
    cols_out = eng.query(question="What are the column names?", session_id="t1")
    assert cols_out["status"] == "ok"
    assert cols_out["row_count"] == 4

    # Verify normalized join detection across sheets
    _, dfs = eng._load_dataframes_for_files([rec["id"]])
    joins = find_validated_joins(dfs)
    assert len(joins) == 1
    assert joins[0].overlap_count == 2


def test_fuzzy_filename_matching_resolves_single_file_with_typo():
    from app.chat_with_data.summary_handler import handle_metadata_query

    def _u(fname: str, col: str):
        return {
            "filename": fname,
            "sheet_name": "Sheet1",
            "table_name": fname.lower().replace(" ", "_"),
            "profile": {
                "row_count": 10,
                "column_count": 1,
                "columns": [{"name": col, "dtype": "str", "null_count": 0, "distinct_count": 10}],
            },
        }

    units = [
        _u("Company_Employee_Benefits_Joinable.xlsx", "healthplan"),
        _u("Company_HR_Supplementary_Data (1).xlsx", "staffid"),
        _u("Company_HR_Sample_Data (1).xlsx", "dept"),
        _u("Company_Employee_Details_Joinable.xlsx", "city"),
    ]
    res = handle_metadata_query(
        "tell me the column names of the file company hr supplemntary data(1)",
        units,
    )
    assert res is not None
    assert len(res["rows"]) == 1
    assert res["rows"][0]["file"] == "Company_HR_Supplementary_Data (1).xlsx"
    assert res["rows"][0]["column_name"] == "staffid"
