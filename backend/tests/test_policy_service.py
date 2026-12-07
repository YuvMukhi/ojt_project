from sqlalchemy.orm import Session

from app.db.models import UserAccess
from app.services.policy_service import PolicyService


def test_viewer_has_no_business_access(db_session: Session):
    viewer = db_session.get(UserAccess, "demo-viewer")
    assert viewer is not None
    eff = PolicyService(db_session).get_effective_policy(viewer)
    assert eff.has_business_access is False
    assert eff.allowed_tables == set()


def test_admin_has_all_tables_and_no_masks(db_session: Session):
    admin = db_session.get(UserAccess, "demo-admin")
    eff = PolicyService(db_session).get_effective_policy(admin)
    assert eff.has_business_access is True
    assert {"employees", "departments", "resignations", "budgets", "expenses", "invoices"}.issubset(eff.allowed_tables)
    assert eff.masked_columns == {}
    assert eff.row_filters == {}


def test_talent_manager_restricted_to_hr_tables_and_dept_filter(db_session: Session):
    mgr = db_session.get(UserAccess, "demo-manager-talent")
    eff = PolicyService(db_session).get_effective_policy(mgr)
    assert "employees" in eff.allowed_tables
    assert "expenses" not in eff.allowed_tables
    assert eff.row_filters["employees"] == "department_code = 'talent'"


def test_analyst_l2_has_salary_mask(db_session: Session):
    analyst = db_session.get(UserAccess, "demo-analyst")
    eff = PolicyService(db_session).get_effective_policy(analyst)
    assert "salary" in eff.masked_columns.get("employees", {})
    assert "email" in eff.masked_columns.get("employees", {})


def test_allowed_schema_prompt_only_includes_permitted_tables_and_matching_metrics(db_session: Session):
    mgr = db_session.get(UserAccess, "demo-manager-talent")
    svc = PolicyService(db_session)
    eff = svc.get_effective_policy(mgr)
    bundle = svc.build_allowed_schema_prompt(eff, "What is our attrition rate?")
    assert "employees" in bundle["schema_text"]
    assert "expenses" not in bundle["schema_text"]
    assert "attrition_rate" in bundle["metrics_text"]
