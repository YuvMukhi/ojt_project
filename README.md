# Analytics & Document Workspace

A unified enterprise web application merging:
1. **Data Analysis (Chat with Data)** — ported from `dsa-aiml-text-to-insight`: multi-file & multi-sheet Excel/CSV upload, dual-layer `INDEPENDENT` vs `RELATED` session context chaining, structured entity extraction, relationship-graph pre-LLM join validation, instant 0-token metadata/summary queries, DuckDB execution, interactive charts, and CSV export.
2. **Document Studio (PPTX & DOCX Automation)** — ported from `updated pptx prod`: Create Branded Deck (PPTX), Template Impersonator (PPTX), Edit Existing Deck (PPTX), Append/Merge Decks (PPTX), and Executive Report (DOCX), backed by real `pptx_brand.py`, `pptx_quality.py`, and `pptx_repair.py` validation gates.

Both modules share a single, clean, corporate Next.js frontend with direct **"Send to Document Studio"** handoff from any data analysis result.

## Quick Start (Zero Docker)

1. Put your Groq API key in `backend/.env` (see `.env.example`).
2. Run:
   ```powershell
   .\run_local.ps1
   ```
3. Open **http://localhost:3000** (API docs at **http://127.0.0.1:8000/docs**).

## Tests
```powershell
cd backend
.\.venv\Scripts\ruff.exe check app tests
.\.venv\Scripts\pytest.exe -v

cd ..\frontend
npm run typecheck
npm run build
```
