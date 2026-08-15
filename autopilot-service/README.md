# Jinear Autopilot service

This service adds durable capture, DeepSeek-assisted task interpretation, personal duration
calibration, safety policies, official API connector foundations, and stable constraint-based
scheduling to Jinear.

See `../AUTOPILOT_ARCHITECTURE.md` for the complete AI, optimizer, connector, privacy, and
safety design. See `../LOCAL_DEVELOPMENT.md` for the full local setup and acceptance test.

## Local development

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
Copy-Item .env.example .env
.venv\Scripts\uvicorn autopilot.main:app --reload --port 8010
```

Open `http://localhost:8010/docs` for the interactive API. Development authentication uses
`X-Autopilot-User` and defaults to `local-user`. Production mode validates Jinear's signed
`JWT` cookie using the same HS512 secret as `jinear-core`.

Capture remains available without a DeepSeek key. The local fallback understands explicit
dates, common relative dates, durations, and priority language. When a key is configured,
`deepseek-v4-flash` returns a schema-validated task draft. A model failure falls back locally
and never loses the original capture.

## Safety contract

Calendar repairs, task changes, file search, and working-copy creation are reversible actions.
Sending, publishing, deleting, purchasing, and overwriting original files always produce an
approval item first. AI and connector clients cannot write directly to the store.

## Current local storage

The local test build uses SQLite in WAL mode at `.data/autopilot.db`. Domain payloads are
versionable JSON records behind `AutopilotStore`; this deliberately keeps the API and solver
independent from the later PostgreSQL adapter.
