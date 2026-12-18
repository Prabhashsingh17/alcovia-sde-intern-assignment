# Alcovia Tools API

Python 3.11+ FastAPI implementation of the Alcovia take-home tool layer.

## Run

Windows:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
.\venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --port 8000
```

macOS/Linux:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:create_app --factory --port 8000
```

Swagger: `http://127.0.0.1:8000/docs`. Registry: `GET /tools`. Execution: `POST /tools/{tool}`. Reset: `POST /reset`.

## Data and findings

All nine original JSON datasets are in `data/`, including `meta.json`, `sample_calls.json`, and the original synthetic records. To redownload:

```sh
python fetch_data.py
```

The data is relational and messy. Student access requires reciprocal parent or coach relationships. Sessions include scheduled, completed and cancelled records. FAQs contain duplicates and a latest dated rescheduling policy. The fixed clock is `meta.now` (`2026-12-21T10:00:00+05:30`), not the system clock.

## API

The eight tools are `list_students`, `get_roadmap`, `list_sessions`, `get_progress`, `search_faqs`, `reschedule_session`, `escalate_to_coach`, and `log_feedback`.

Request shape:

```json
{"caller_id":"P001","role":"parent","args":{"student_id":"ST001","status":"upcoming"}}
```

Success: `{"ok":true,"data":...}`. Application errors use `{"ok":false,"error":{"code":"...","message":"..."}}` with HTTP 200.

## Assumptions and design

Trusted-caller identity is accepted as supplied for this assignment. Teen, parent and coach scopes are checked before each tool. Output is allowlisted, so private contacts and internal session notes are not returned. Internal FAQs require the coach role.

Rescheduling uses the latest FAQ policy, fixed-clock notice and monthly checks, scheduled-session eligibility, same-student and same-mentor conflicts, and 30 December through 3 January winter break. Adjacent intervals remain valid. Successful actions append JSONL records and are resettable. State is process-local only.

No notification, database, authentication provider or LLM is implemented.

## Tests

```powershell
.\venv\Scripts\python.exe -m pytest -v --tb=short
```

Latest result: 42 tests passed, 0 failed, 0 skipped.

Original assignment: https://github.com/gaurav-alcovia/sde-intern-take-home
