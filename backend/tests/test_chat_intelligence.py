"""Unit tests for the enhanced chat-with-data intelligence (ported from dsa-aiml-text-to-insight)."""

from __future__ import annotations

import pandas as pd

from app.db.models import UploadedFile
from app.services.chat_intelligence import (
    classify_metadata_intent,
    classify_query_context,
    deduplicate_columns,
    extract_query_entities,
    handle_file_metadata_query,
    validate_dataframe_pair_join,
)


def test_context_classifier_detects_followup_vs_independent():
    prior = [{"user_query": "Show active employees by department", "sql": "SELECT ...", "answer": "..."}]

    is_ind, _ = classify_query_context("Now filter by Europe", prior)
    assert is_ind is False

    is_ind, _ = classify_query_context("Which of them work overtime?", prior)
    assert is_ind is False

    is_ind, _ = classify_query_context("Also include average salary", prior)
    assert is_ind is False

    is_ind, _ = classify_query_context("Show me all overdue invoices", prior)
    assert is_ind is True


def test_entity_extractor_resolves_synonyms_and_conditions():
    res = extract_query_entities("What is the average CTC by dept where rating > 3?")
    assert "salary" in res["attributes"]
    assert "department_code" in res["attributes"]
    assert "performance_rating" in res["attributes"]
    assert "average" in res["metrics"]
    assert res["output_type"] == "aggregation"
    assert any("performance_rating" in c for c in res["conditions"])


def test_metadata_intent_classifier_and_instant_summary():
    assert classify_metadata_intent("What are the columns in sales.csv?") == "INTENT_COLUMNS"
    assert classify_metadata_intent("Summarize my dataset") == "INTENT_SUMMARY"
    assert classify_metadata_intent("Add a column for bonus") == "NONE"
    assert classify_metadata_intent("Average salary by department") == "NONE"

    fake_file = UploadedFile(
        id="f1",
        user_id="u1",
        original_name="sales.csv",
        table_name="u_sales_123456",
        storage_path="uploads/u1/f1.csv",
        size_bytes=100,
        profile_json={
            "row_count": 10,
            "column_count": 2,
            "columns": [
                {"name": "region", "dtype": "object", "null_count": 0, "distinct_count": 3, "sample_values": ["US", "EU"]},
                {"name": "revenue", "dtype": "float64", "null_count": 0, "distinct_count": 10, "min": 100, "max": 900},
            ],
        },
    )
    out = handle_file_metadata_query("Summarize sales.csv", [fake_file])
    assert out is not None
    assert len(out["rows"]) == 2
    assert out["rows"][0]["column"] == "region"


def test_relationship_graph_join_validator_normalized_overlap():
    df_emp = pd.DataFrame({"emp_id": ["E001", "E002", "E003"], "dept": ["HR", "Eng", "Sales"]})
    df_pay = pd.DataFrame({"StaffID": ["e001 ", "E002", "E999"], "bonus": [5000, 7000, 3000]})

    cands = validate_dataframe_pair_join("employees_csv", df_emp, "payroll_csv", df_pay)
    assert len(cands) == 1
    assert cands[0].left_column == "emp_id"
    assert cands[0].right_column == "StaffID"
    assert cands[0].overlap_count == 2
    assert cands[0].family == "employee_id"


def test_deduplicate_columns():
    assert deduplicate_columns(["id", "salary", "salary", "salary"]) == ["id", "salary", "salary_1", "salary_2"]
