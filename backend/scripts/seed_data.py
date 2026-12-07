"""Seed script for InsightForge.

Populates:
  - Schema "business": 5 departments, 6 job levels, 1,500 IBM-HR-inspired employees
    with hire & resignation dates through 2026, plus finance budgets, monthly expenses,
    and invoices across departments & regions.
  - Schema "app": demo access profiles, RBAC/ABAC policies, 10 semantic metric definitions,
    and 2 starter branded report templates (PPTX + DOCX).
"""

from __future__ import annotations

import random
import sys
from datetime import date, timedelta
from pathlib import Path

from faker import Faker
from sqlalchemy import func, select
from sqlalchemy.orm import Session

# Allow running as `python scripts/seed_data.py` from backend/
ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.db.models import (  # noqa: E402
    Base,
    Budget,
    Department,
    Employee,
    Expense,
    Invoice,
    JobLevel,
    MetricDefinition,
    Policy,
    Resignation,
    Template,
    UserAccess,
)
from app.db.session import SessionLocal, engine  # noqa: E402
from app.services.storage import get_storage  # noqa: E402

DEPARTMENTS = [
    (1, "talent", "Talent & People", "Priya Sharma", "CC-100"),
    (2, "finance", "Finance & Accounting", "Marcus Vance", "CC-200"),
    (3, "engineering", "Engineering", "Elena Rostova", "CC-300"),
    (4, "sales", "Global Sales", "David Okafor", "CC-400"),
    (5, "operations", "Business Operations", "Hannah Kim", "CC-500"),
]

JOB_LEVELS = [
    (1, "L1", "Associate", 52000, 72000),
    (2, "L2", "Specialist", 70000, 96000),
    (3, "L3", "Senior", 95000, 130000),
    (4, "L4", "Lead / Staff", 125000, 168000),
    (5, "L5", "Manager", 150000, 205000),
    (6, "L6", "Director / VP", 195000, 285000),
]

JOB_ROLES = {
    "talent": ["HR Business Partner", "Talent Acquisition Specialist", "People Analyst", "L&D Coordinator", "Compensation Specialist"],
    "finance": ["Financial Analyst", "Senior Accountant", "FP&A Manager", "Accounts Payable Lead", "Controller"],
    "engineering": ["Software Engineer", "Data Engineer", "DevOps Engineer", "QA Engineer", "Engineering Manager"],
    "sales": ["Account Executive", "Sales Development Rep", "Solutions Consultant", "Enterprise AE", "Regional Sales Manager"],
    "operations": ["Operations Analyst", "Supply Chain Specialist", "Program Manager", "Procurement Lead", "Operations Manager"],
}

REGIONS = ["North America", "Europe", "APAC", "LATAM"]
GENDERS = ["Female", "Male", "Non-binary"]
RESIGNATION_REASONS = [
    "Better compensation",
    "Career growth",
    "Relocation",
    "Work-life balance",
    "Manager alignment",
    "Returning to school",
]
EXPENSE_CATEGORIES = ["Payroll", "Cloud", "Software", "Marketing", "Travel", "Recruiting", "Facilities"]
VENDORS = [
    "CloudScale Systems",
    "Workday Suite",
    "Global Travel Co",
    "Apex Recruiting",
    "MetricSoft SaaS",
    "Metro Facilities Ltd",
    "NorthStar Media",
    "SecureNet Corp",
]

ALL_HR_COLUMNS = {
    "departments": ["id", "code", "name", "head_name", "cost_center"],
    "job_levels": ["id", "level_code", "title", "min_salary", "max_salary"],
    "employees": [
        "id", "employee_code", "full_name", "email", "department_id", "department_code",
        "job_level_id", "job_role", "region", "gender", "age", "hire_date", "status",
        "salary", "performance_rating", "job_satisfaction", "overtime", "years_at_company",
    ],
    "resignations": [
        "id", "employee_id", "department_code", "region", "resignation_date",
        "reason", "voluntary", "exit_interview_score",
    ],
}

ALL_FINANCE_COLUMNS = {
    "departments": ["id", "code", "name", "head_name", "cost_center"],
    "budgets": ["id", "fiscal_year", "quarter", "department_code", "region", "category", "allocated_amount", "actual_amount"],
    "expenses": ["id", "expense_date", "fiscal_month", "department_code", "region", "category", "vendor", "amount", "status"],
    "invoices": ["id", "invoice_number", "invoice_date", "due_date", "department_code", "region", "vendor", "amount", "status"],
}

ALL_BUSINESS_COLUMNS = {**ALL_HR_COLUMNS, **ALL_FINANCE_COLUMNS}

SALARY_BAND_EXPR = (
    "CASE WHEN salary < 75000 THEN 'Band A (<$75k)' "
    "WHEN salary < 120000 THEN 'Band B ($75k-$120k)' "
    "WHEN salary < 170000 THEN 'Band C ($120k-$170k)' "
    "ELSE 'Band D ($170k+)' END"
)


def seed_business_data(db: Session, employee_count: int = 1500) -> None:
    existing = db.scalar(select(func.count(Employee.id)))
    if existing and existing >= employee_count:
        return

    rng = random.Random(42)
    fake = Faker()
    Faker.seed(42)

    # Departments
    for dept_id, code, name, head, cc in DEPARTMENTS:
        if db.get(Department, dept_id) is None:
            db.add(Department(id=dept_id, code=code, name=name, head_name=head, cost_center=cc))

    # Job levels
    for lvl_id, code, title, min_s, max_s in JOB_LEVELS:
        if db.get(JobLevel, lvl_id) is None:
            db.add(JobLevel(id=lvl_id, level_code=code, title=title, min_salary=min_s, max_salary=max_s))
    db.flush()

    # Employees + Resignations
    dept_weights = [0.12, 0.14, 0.36, 0.22, 0.16]
    level_weights = [0.22, 0.28, 0.25, 0.13, 0.08, 0.04]
    region_weights = [0.45, 0.27, 0.20, 0.08]
    gender_weights = [0.47, 0.50, 0.03]

    today_ref = date(2026, 12, 1)
    resignation_id = 1
    employees_batch: list[Employee] = []
    resignations_batch: list[Resignation] = []

    for emp_id in range(1, employee_count + 1):
        dept = rng.choices(DEPARTMENTS, weights=dept_weights, k=1)[0]
        dept_id, dept_code = dept[0], dept[1]
        lvl = rng.choices(JOB_LEVELS, weights=level_weights, k=1)[0]
        lvl_id, _, _, min_s, max_s = lvl
        region = rng.choices(REGIONS, weights=region_weights, k=1)[0]
        gender = rng.choices(GENDERS, weights=gender_weights, k=1)[0]
        job_role = rng.choice(JOB_ROLES[dept_code])

        days_ago = rng.randint(60, 365 * 8)
        hire_date = today_ref - timedelta(days=days_ago)
        age = rng.randint(22, 60)
        salary = round(rng.uniform(min_s, max_s), 2)
        overtime = rng.random() < (0.34 if dept_code in ("sales", "engineering") else 0.18)
        job_sat = rng.choices([1, 2, 3, 4], weights=[0.14, 0.22, 0.36, 0.28], k=1)[0]
        perf = rng.choices([1, 2, 3, 4, 5], weights=[0.04, 0.10, 0.48, 0.28, 0.10], k=1)[0]

        # Realistic attrition probability (~16% overall, higher with overtime + low satisfaction)
        attrition_prob = 0.10 + (0.09 if overtime else 0.0) + (0.10 if job_sat <= 2 else 0.0)
        resigned = rng.random() < attrition_prob

        status = "resigned" if resigned else "active"
        if resigned:
            min_resign = max(hire_date + timedelta(days=45), date(2024, 1, 1))
            if min_resign >= today_ref:
                resign_date = today_ref - timedelta(days=rng.randint(1, 30))
            else:
                span = (today_ref - min_resign).days
                resign_date = min_resign + timedelta(days=rng.randint(0, max(1, span)))
            tenure_years = round(max(0.1, (resign_date - hire_date).days / 365.25), 2)
            resignations_batch.append(
                Resignation(
                    id=resignation_id,
                    employee_id=emp_id,
                    department_code=dept_code,
                    region=region,
                    resignation_date=resign_date,
                    reason=rng.choice(RESIGNATION_REASONS),
                    voluntary=rng.random() < 0.84,
                    exit_interview_score=rng.randint(1, 5),
                )
            )
            resignation_id += 1
        else:
            tenure_years = round(max(0.1, (today_ref - hire_date).days / 365.25), 2)

        full_name = fake.name()
        employees_batch.append(
            Employee(
                id=emp_id,
                employee_code=f"EMP-{emp_id:05d}",
                full_name=full_name,
                email=f"emp{emp_id:05d}@insightforge.example",
                department_id=dept_id,
                department_code=dept_code,
                job_level_id=lvl_id,
                job_role=job_role,
                region=region,
                gender=gender,
                age=age,
                hire_date=hire_date,
                status=status,
                salary=salary,
                performance_rating=perf,
                job_satisfaction=job_sat,
                overtime=overtime,
                years_at_company=tenure_years,
            )
        )

    db.add_all(employees_batch)
    db.flush()
    db.add_all(resignations_batch)

    # Finance: Budgets (2024..2026, Q1..Q4, per department & category)
    budget_id = 1
    budgets_batch: list[Budget] = []
    for fy in (2024, 2025, 2026):
        for q in (1, 2, 3, 4):
            for _, dept_code, _, _, _ in DEPARTMENTS:
                for cat in EXPENSE_CATEGORIES[:5]:
                    region = rng.choice(REGIONS)
                    allocated = round(rng.uniform(45000, 320000), 2)
                    variance = rng.uniform(0.84, 1.14)
                    actual = round(allocated * variance, 2)
                    budgets_batch.append(
                        Budget(
                            id=budget_id,
                            fiscal_year=fy,
                            quarter=q,
                            department_code=dept_code,
                            region=region,
                            category=cat,
                            allocated_amount=allocated,
                            actual_amount=actual,
                        )
                    )
                    budget_id += 1
    db.add_all(budgets_batch)

    # Finance: Monthly Expenses (2025-01 through 2026-12)
    expense_id = 1
    expenses_batch: list[Expense] = []
    for fy in (2025, 2026):
        for month in range(1, 13):
            for _, dept_code, _, _, _ in DEPARTMENTS:
                for _ in range(3):
                    day = rng.randint(1, 28)
                    exp_date = date(fy, month, day)
                    expenses_batch.append(
                        Expense(
                            id=expense_id,
                            expense_date=exp_date,
                            fiscal_month=f"{fy}-{month:02d}",
                            department_code=dept_code,
                            region=rng.choice(REGIONS),
                            category=rng.choice(EXPENSE_CATEGORIES),
                            vendor=rng.choice(VENDORS),
                            amount=round(rng.uniform(1200, 48000), 2),
                            status=rng.choices(["approved", "pending", "rejected"], weights=[0.84, 0.11, 0.05], k=1)[0],
                        )
                    )
                    expense_id += 1
    db.add_all(expenses_batch)

    # Finance: Invoices (300 invoices)
    invoices_batch: list[Invoice] = []
    for inv_id in range(1, 301):
        dept = rng.choice(DEPARTMENTS)
        inv_date = date(2025, 1, 1) + timedelta(days=rng.randint(0, 690))
        due_date = inv_date + timedelta(days=30)
        invoices_batch.append(
            Invoice(
                id=inv_id,
                invoice_number=f"INV-{inv_date.year}-{inv_id:05d}",
                invoice_date=inv_date,
                due_date=due_date,
                department_code=dept[1],
                region=rng.choice(REGIONS),
                vendor=rng.choice(VENDORS),
                amount=round(rng.uniform(2500, 95000), 2),
                status=rng.choices(["paid", "unpaid", "overdue"], weights=[0.72, 0.18, 0.10], k=1)[0],
            )
        )
    db.add_all(invoices_batch)
    db.commit()


def seed_policies(db: Session) -> None:
    policies_spec = [
        {
            "name": "admin_all_l1",
            "role": "admin",
            "level": 1,
            "department": "all",
            "allowed_tables": list(ALL_BUSINESS_COLUMNS.keys()),
            "allowed_columns": ALL_BUSINESS_COLUMNS,
            "masked_columns": {},
            "row_filter_template": {},
            "max_rows": 500,
        },
        {
            "name": "manager_talent_l1",
            "role": "manager",
            "level": 1,
            "department": "talent",
            "allowed_tables": list(ALL_HR_COLUMNS.keys()),
            "allowed_columns": ALL_HR_COLUMNS,
            "masked_columns": {},
            "row_filter_template": {
                "employees": "department_code = '{department}'",
                "resignations": "department_code = '{department}'",
            },
            "max_rows": 500,
        },
        {
            "name": "manager_finance_l1",
            "role": "manager",
            "level": 1,
            "department": "finance",
            "allowed_tables": list(ALL_FINANCE_COLUMNS.keys()),
            "allowed_columns": ALL_FINANCE_COLUMNS,
            "masked_columns": {},
            "row_filter_template": {
                "budgets": "department_code = '{department}'",
                "expenses": "department_code = '{department}'",
                "invoices": "department_code = '{department}'",
            },
            "max_rows": 500,
        },
        {
            "name": "analyst_all_l2",
            "role": "analyst",
            "level": 2,
            "department": "all",
            "allowed_tables": list(ALL_BUSINESS_COLUMNS.keys()),
            "allowed_columns": ALL_BUSINESS_COLUMNS,
            "masked_columns": {
                "employees": {
                    "salary": SALARY_BAND_EXPR,
                    "email": "'***@redacted'",
                }
            },
            "row_filter_template": {},
            "max_rows": 300,
        },
        {
            "name": "analyst_talent_l2",
            "role": "analyst",
            "level": 2,
            "department": "talent",
            "allowed_tables": list(ALL_HR_COLUMNS.keys()),
            "allowed_columns": ALL_HR_COLUMNS,
            "masked_columns": {
                "employees": {
                    "salary": SALARY_BAND_EXPR,
                    "email": "'***@redacted'",
                }
            },
            "row_filter_template": {},
            "max_rows": 300,
        },
        {
            "name": "analyst_finance_l2",
            "role": "analyst",
            "level": 2,
            "department": "finance",
            "allowed_tables": list(ALL_FINANCE_COLUMNS.keys()),
            "allowed_columns": ALL_FINANCE_COLUMNS,
            "masked_columns": {},
            "row_filter_template": {},
            "max_rows": 300,
        },
        {
            "name": "analyst_talent_l3_masked",
            "role": "analyst",
            "level": 3,
            "department": "talent",
            "allowed_tables": ["departments", "employees", "resignations"],
            "allowed_columns": {
                "departments": ["id", "code", "name"],
                "employees": [
                    "id", "department_code", "job_role", "region", "status",
                    "salary", "performance_rating", "job_satisfaction", "overtime", "years_at_company",
                ],
                "resignations": ["id", "department_code", "region", "resignation_date", "reason", "voluntary"],
            },
            "masked_columns": {
                "employees": {
                    "salary": "NULL",
                }
            },
            "row_filter_template": {
                "employees": "region = '{region}'",
            },
            "max_rows": 200,
        },
    ]

    for spec in policies_spec:
        existing = db.scalar(select(Policy).where(Policy.name == spec["name"]))
        if existing is None:
            db.add(Policy(**spec))
    db.commit()


def seed_metrics(db: Session) -> None:
    metrics = [
        (
            "attrition_rate",
            ["attrition", "turnover", "churn rate", "resignation rate"],
            "ROUND(100.0 * SUM(CASE WHEN status = 'resigned' THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2)",
            "Percentage of employees with status='resigned' out of total employees.",
            "employees",
        ),
        (
            "active_headcount",
            ["headcount", "active employees", "current staff"],
            "SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END)",
            "Count of currently active employees.",
            "employees",
        ),
        (
            "average_tenure",
            ["avg tenure", "mean years at company"],
            "ROUND(AVG(years_at_company), 2)",
            "Average years at company across employees.",
            "employees",
        ),
        (
            "overtime_rate",
            ["overtime percentage", "overtime share"],
            "ROUND(100.0 * SUM(CASE WHEN overtime THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2)",
            "Percentage of employees working overtime.",
            "employees",
        ),
        (
            "average_salary",
            ["avg salary", "mean compensation", "mean pay"],
            "ROUND(AVG(salary), 2)",
            "Average annual salary in USD (subject to column masking).",
            "employees",
        ),
        (
            "voluntary_exit_rate",
            ["voluntary attrition", "voluntary resignations"],
            "ROUND(100.0 * SUM(CASE WHEN voluntary THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2)",
            "Share of resignations that were voluntary.",
            "resignations",
        ),
        (
            "budget_utilization",
            ["budget burn", "spend vs budget", "budget usage"],
            "ROUND(100.0 * SUM(actual_amount) / NULLIF(SUM(allocated_amount), 0), 2)",
            "Actual spend as a percentage of allocated budget.",
            "budgets",
        ),
        (
            "budget_variance",
            ["over budget", "budget delta"],
            "ROUND(SUM(actual_amount - allocated_amount), 2)",
            "Difference between actual spend and allocated budget (positive = over budget).",
            "budgets",
        ),
        (
            "total_approved_expenses",
            ["approved spend", "approved expenses"],
            "ROUND(SUM(CASE WHEN status = 'approved' THEN amount ELSE 0 END), 2)",
            "Total USD value of approved expenses.",
            "expenses",
        ),
        (
            "overdue_invoice_total",
            ["overdue invoices", "past due amount"],
            "ROUND(SUM(CASE WHEN status = 'overdue' THEN amount ELSE 0 END), 2)",
            "Total USD amount of overdue invoices.",
            "invoices",
        ),
    ]
    for name, synonyms, expr, desc, hint in metrics:
        existing = db.scalar(select(MetricDefinition).where(MetricDefinition.name == name))
        if existing is None:
            db.add(
                MetricDefinition(
                    name=name,
                    synonyms=synonyms,
                    sql_expression=expr,
                    description=desc,
                    table_hint=hint,
                )
            )
    db.commit()


def seed_demo_users(db: Session) -> None:
    demo_users = [
        ("demo-admin", "admin@insightforge.local", "Alex Rivera (Admin)", "admin", 1, "all", None),
        ("demo-manager-talent", "hr.manager@insightforge.local", "Priya Sharma (HR Manager)", "manager", 1, "talent", "North America"),
        ("demo-manager-finance", "fin.manager@insightforge.local", "Marcus Vance (Finance Manager)", "manager", 1, "finance", "Europe"),
        ("demo-analyst", "analyst@insightforge.local", "Jordan Lee (Analyst L2)", "analyst", 2, "all", None),
        ("demo-analyst-l3", "junior.hr@insightforge.local", "Sam Patel (HR Analyst L3)", "analyst", 3, "talent", "North America"),
        ("demo-viewer", "viewer@insightforge.local", "Casey Morgan (Viewer)", "viewer", 3, "none", None),
    ]
    for uid, email, name, role, level, dept, region in demo_users:
        if db.get(UserAccess, uid) is None:
            db.add(
                UserAccess(
                    user_id=uid,
                    email=email,
                    name=name,
                    role=role,
                    level=level,
                    department=dept,
                    region=region,
                    updated_by="seed_script",
                )
            )
    db.commit()


def seed_starter_templates(db: Session) -> None:
    """Create one starter branded PPTX and one DOCX template if none exist."""
    existing = db.scalar(select(func.count(Template.id)))
    if existing and existing > 0:
        return

    from docx import Document
    from pptx import Presentation
    from pptx.util import Inches

    storage = get_storage()

    # 1. Starter PPTX template
    prs = Presentation()
    slide1 = prs.slides.add_slide(prs.slide_layouts[0])
    slide1.shapes.title.text = "{{report_title}}"
    if len(slide1.placeholders) > 1:
        slide1.placeholders[1].text = "{{report_subtitle}}"

    slide2 = prs.slides.add_slide(prs.slide_layouts[1])
    slide2.shapes.title.text = "{{section_1_title}}"
    if len(slide2.placeholders) > 1:
        slide2.placeholders[1].text = "{{section_1_summary}}"

    slide3 = prs.slides.add_slide(prs.slide_layouts[5])
    slide3.shapes.title.text = "{{chart_slide_title}}"
    tb = slide3.shapes.add_textbox(Inches(0.6), Inches(1.8), Inches(4.0), Inches(4.5))
    tb.text_frame.text = "{{chart_takeaways}}"
    chart_slot = slide3.shapes.add_textbox(Inches(4.8), Inches(1.8), Inches(4.6), Inches(4.5))
    chart_slot.text_frame.text = "{{chart_1}}"

    pptx_path = "templates/starter-executive-deck.pptx"
    pptx_local = storage.resolve_local_path(pptx_path)
    pptx_local.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(pptx_local))

    # 2. Starter DOCX template
    doc = Document()
    doc.add_heading("{{report_title}}", level=0)
    doc.add_paragraph("{{report_subtitle}}")
    doc.add_heading("Executive Summary", level=1)
    doc.add_paragraph("{{section_1_summary}}")
    doc.add_heading("Key Findings & Visuals", level=1)
    doc.add_paragraph("{{chart_takeaways}}")
    doc.add_paragraph("{{chart_1}}")
    doc.add_heading("Supporting Data Table", level=1)
    doc.add_paragraph("{{table_1}}")

    docx_path = "templates/starter-executive-brief.docx"
    docx_local = storage.resolve_local_path(docx_path)
    docx_local.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(docx_local))

    from app.agents.template_analyst import analyze_template

    db.add(
        Template(
            id="tpl-starter-pptx",
            name="Executive Deck (Starter PPTX)",
            file_type="pptx",
            storage_path=pptx_path,
            analysis_json=analyze_template(pptx_local, "pptx"),
            uploaded_by="demo-admin",
        )
    )
    db.add(
        Template(
            id="tpl-starter-docx",
            name="Executive Brief (Starter DOCX)",
            file_type="docx",
            storage_path=docx_path,
            analysis_json=analyze_template(docx_local, "docx"),
            uploaded_by="demo-admin",
        )
    )
    db.commit()


def run_seed(db: Session | None = None, employee_count: int = 1500, include_templates: bool = True) -> None:
    Base.metadata.create_all(bind=engine)
    own_session = db is None
    session = db or SessionLocal()
    try:
        seed_business_data(session, employee_count=employee_count)
        seed_policies(session)
        seed_metrics(session)
        seed_demo_users(session)
        if include_templates:
            try:
                seed_starter_templates(session)
            except Exception as exc:
                print(f"[seed] Skipping starter templates: {exc}")
        print("[seed] InsightForge seed complete.")
    finally:
        if own_session:
            session.close()


if __name__ == "__main__":
    run_seed()
