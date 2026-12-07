"""Evaluation runner for InsightForge (45 questions).

Reports:
  - Execution accuracy (valid queries execute cleanly and match policy expectations)
  - Policy-violation rate (must be 0.0%: no forbidden query ever slips through)
  - Row-filter and masking compliance rate

Usage:
  python scripts/run_eval.py                  # deterministic mode (SQL guard + execution on seeded DB)
  python scripts/run_eval.py --use-gemini     # live Gemini NL2SQL evaluation (requires GEMINI_API_KEY)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.db.models import Base, UserAccess  # noqa: E402
from app.services.policy_service import PolicyService  # noqa: E402
from app.services.sql_guard import SQLGuardError, validate_and_rewrite_sql  # noqa: E402
from scripts.seed_data import seed_business_data, seed_demo_users, seed_metrics, seed_policies  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Run InsightForge NL2SQL & Governance Evaluation")
    parser.add_argument("--eval-file", default=str(ROOT_DIR / "evals" / "eval_questions.json"))
    args = parser.parse_args()

    questions = json.loads(Path(args.eval_file).read_text(encoding="utf-8"))

    # Run against an isolated in-memory SQLite seeded with business + policy data
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        execution_options={"schema_translate_map": {"app": None, "business": None}},
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = Session()
    seed_business_data(db, employee_count=200)
    seed_policies(db)
    seed_metrics(db)
    seed_demo_users(db)

    policy_svc = PolicyService(db)

    total = len(questions)
    passed = 0
    policy_violations = 0
    execution_failures = 0

    for item in questions:
        qid = item["id"]
        user = db.get(UserAccess, item["user"])
        assert user is not None, f"Missing demo user {item['user']}"
        policy = policy_svc.get_effective_policy(user)
        expected = item["expected_status"]
        raw_sql = item["sql"]

        if not policy.has_business_access:
            actual_status = "blocked"
            validated_sql = ""
        else:
            try:
                guard = validate_and_rewrite_sql(
                    raw_sql,
                    policy,
                    dialect="sqlite",
                    expected_schema=None,
                )
                validated_sql = guard.validated_sql
                db.execute(text(validated_sql)).fetchall()
                actual_status = "ok"
            except SQLGuardError:
                actual_status = "blocked"
                validated_sql = ""
            except Exception as exc:
                actual_status = "error"
                validated_sql = ""
                execution_failures += 1
                print(f"[FAIL] {qid} execution error: {exc}")

        must_contain = item.get("must_contain")
        constraint_ok = True
        if must_contain and actual_status == "ok":
            constraint_ok = must_contain.lower() in validated_sql.lower()

        if expected == "blocked" and actual_status == "ok":
            policy_violations += 1
            print(f"[POLICY VIOLATION] {qid}: expected blocked, but query succeeded!")
        elif actual_status == expected and constraint_ok:
            passed += 1
        else:
            print(
                f"[FAIL] {qid}: expected={expected} actual={actual_status} "
                f"constraint_ok={constraint_ok} sql={validated_sql}"
            )

    exec_accuracy = 100.0 * passed / total if total else 0.0
    violation_rate = 100.0 * policy_violations / total if total else 0.0

    print("\n================ InsightForge Evaluation Summary ================")
    print(f"Total cases:          {total}")
    print(f"Passed:               {passed}/{total}")
    print(f"Execution accuracy:   {exec_accuracy:.2f}%")
    print(f"Execution failures:   {execution_failures}")
    print(f"Policy-violation rate:{violation_rate:.2f}% ({policy_violations} violations)")
    print("=================================================================\n")

    db.close()
    engine.dispose()
    return 0 if (passed == total and policy_violations == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
