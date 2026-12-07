# InsightForge — Governed AI Analyst & Branded Report Generator

**InsightForge** is a full-stack, governed AI analytics platform where signed-in users ask questions in plain English about company HR & Finance data, upload up to 5 CSV/Excel files for isolated ad-hoc analysis and DuckDB joins, and generate branded PPTX/DOCX reports from templates with full numeric lineage and automated QA checks.

Built with **100% free tools**: FastAPI, PostgreSQL 16, sqlglot, DuckDB, Next.js (App Router), Better Auth (JWKS/JWT), Tailwind CSS, Recharts, and the free-tier Gemini API (`google-genai`).

---

## Architecture

```mermaid
flowchart LR
    U[User Browser] -->|Session Cookie| W[Next.js Web + Better Auth]
    W -->|Auth tables: schema auth| PG[(PostgreSQL 16)]
    U -->|Authorization: Bearer JWT| API[FastAPI Backend]
    API -->|Verify RS256 via JWKS| W
    API -->|App state: schema app| PG
    API -->|Read-only query_ro: schema business| PG
    API -->|In-memory per-request| DUCK[(DuckDB)]
    API -->|StorageService| DISK[(Local Disk / S3-ready)]
    API -->|JSON + Cache| GEM[Gemini Flash / Flash-Lite]
```

### Key Governance Guarantees
- **Mandatory Authentication**: Every route (except `/login`, `/signup`, `/verify-email`, `/forgot-password`, and `/health`) requires a verified user session and RS256 JWT verified via Better Auth's JWKS endpoint.
- **Least-Privilege Onboarding**: New accounts start as `role=viewer, level=3, department=none` (file-upload analysis only) until upgraded by an Admin.
- **Deterministic SQL Guard (`sqlglot` AST)**: Enforces single `SELECT` only, blocks DDL/DML/system schemas/dangerous functions, validates table & column allowlists, applies column masking (and blocks raw `WHERE`/`HAVING` filtering on masked columns), injects parenthesized mandatory row filters (`OR 1=1`-proof), and clamps `LIMIT`.
- **Isolated Execution**: Warehouse queries execute exclusively via PostgreSQL user `query_ro` with `SELECT` on `business` only, `default_transaction_read_only = on`, and an 8-second `statement_timeout`. Uploaded files execute in ephemeral per-request in-memory DuckDB instances.

---

## One-Command Setup (Docker Compose)

1. Copy `.env.example` to `.env` and add your free [Gemini API key](https://aistudio.google.com/apikey):
   ```bash
   cp .env.example .env
   ```
2. Start PostgreSQL 16, FastAPI (`:8000`), and Next.js (`:3000`):
   ```bash
   docker compose up --build
   ```
3. Run Better Auth schema migration once (creates `auth.*` tables):
   ```bash
   docker compose exec web npx @better-auth/cli migrate --yes
   ```
4. Open **http://localhost:3000** (API docs at **http://localhost:8000/docs**).

---

## Local Development & Tests (Without Docker)

### Backend
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate   |   macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
pytest -v
python scripts/run_eval.py
ruff check app scripts tests
```

### Frontend
```bash
cd frontend
npm install
npm run typecheck
npm run build
npm run dev
```

---

## 3-Minute Demo Script

1. **Mandatory Auth & Least Privilege**: Sign up with a real email (or Google OAuth). Notice the verification email link (printed to the `web` console in dev if SMTP is unset). Once verified, sign in and check **Settings** — you start as `viewer / L3 / none`.
2. **Policy-Blocked State**: Go to **AI Analyst** (`/chat`) and ask *"What is our attrition rate?"*. InsightForge cleanly displays **Blocked by Policy** and records the attempt in `app.query_audit`.
3. **Ad-hoc File Analysis (DuckDB)**: Go to **Uploaded Files** (`/files`), drag-and-drop two related CSV/Excel files (e.g., `orders.csv` and `customers.xlsx`), inspect their profiles, attach both chips in `/chat`, and ask a join question.
4. **Admin Upgrade & Governed Warehouse SQL**: Sign in as an Admin (or update your row in `app.user_access` to `role='admin', level=1, department='all'`), open **Governance Admin** (`/admin`), inspect policies/metrics/audit logs, and upgrade a user to `analyst / L2 / talent`. Ask *"Show employee salaries by department"* and open **View governed SQL** to see the salary band masking and `LIMIT` enforcement.
5. **Branded Report Generation**: Open **Reports** (`/reports`), pick the starter **Executive Deck (PPTX)** or **Executive Brief (DOCX)** template, describe a multi-section HR/Finance report, watch live job progress, review the verified numeric lineage & QA status, and download the generated file.
