# Enterprise Legacy Code Modernization Intelligence

Upload a legacy COBOL codebase and use generative AI to see what it contains, how its parts connect, which business rules it holds, and how to modernize it. Findings are AI-generated and link back to the exact source lines, so people can check them.

> **Status: AI extraction.** You can upload COBOL code, let AI find programs, calls and data use, and explore the dependency graph. Explanations and business rules follow in Phase 4. Steps marked with a phase do not work until that phase is finished. See [plan.md](plan.md) for progress.

## Contents

1. [Project structure](#1-project-structure)
2. [Requirements](#2-requirements)
3. [Install and run locally](#3-install-and-run-locally)
4. [Configuration](#4-configuration)
5. [Tests](#5-tests)
6. [Deploy to production](#6-deploy-to-production)
7. [Operate](#7-operate)
8. [Troubleshooting](#8-troubleshooting)

## 1. Project structure

Items without a "Phase" note exist now.

```text
enterprise-legacy-intelligence/
├── README.md                 Setup and deployment guide
├── plan.md                   Scope, status, decisions
├── CLAUDE.md                 Rules for AI-assisted work in this project
├── .env.example              Settings template
├── backend/
│   ├── pyproject.toml        Python dependencies
│   ├── alembic.ini
│   ├── migrations/           Database migrations
│   ├── app/
│   │   ├── main.py           API entry point
│   │   ├── config.py         Settings
│   │   ├── database.py       Database connection
│   │   ├── logging.py        Log format and level
│   │   ├── errors.py         Errors shown to the user
│   │   ├── worker.py         Background job process
│   │   ├── api/              HTTP routes
│   │   ├── models/           Database tables
│   │   ├── schemas/          Request and response types
│   │   ├── services/         Projects, uploads, job queue
│   │   ├── ingestion/        Safe ZIP extraction, inventory
│   │   ├── ai/               Providers, extraction, citation check, redaction
│   │   ├── graph/            Dependencies, impact analysis
│   │   ├── modernization/    Risk, recommendations, roadmap      (Phase 5)
│   │   └── conversion/       Draft COBOL-to-Python conversion    (Phase 6)
│   ├── evals/                AI accuracy test with hand-checked results
│   └── tests/
├── frontend/
│   ├── package.json
│   ├── src/
│   │   ├── api/              API client
│   │   ├── components/       Shared interface parts
│   │   └── pages/            Status, projects, graph, source
│   └── tests/
├── samples/                  Small legacy systems for testing
├── deploy/                                                      (Phase 8)
│   ├── docker-compose.yml
│   ├── backend.Dockerfile
│   ├── frontend.Dockerfile
│   └── Caddyfile             HTTPS and routing
└── .github/workflows/        Automated checks (not yet run on GitHub)
```

## 2. Requirements

| Tool | Needed for | Check |
|---|---|---|
| Python 3.14 | Backend | `python --version` |
| Node.js 22.13 or later | Frontend | `node -v` |
| Git | Source control | `git --version` |
| Ollama | Local AI | `ollama --version` |
| Docker with Compose | Production server only | `docker compose version` |

Local development uses SQLite by default, so it needs neither Docker nor PostgreSQL. PostgreSQL is optional; see [Configuration](#4-configuration).

## 3. Install and run locally

Commands are for Windows PowerShell. Run each block from the project root.

### Step 1: Create the settings file

```powershell
Copy-Item .env.example .env
```

### Step 2: Install the backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
alembic upgrade head
```

### Step 3: Start the API

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload
```

API documentation: <http://localhost:8000/docs>

### Step 4: Start the worker in a second terminal

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m app.worker
```

### Step 5: Start the frontend in another terminal

```powershell
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>. The page should say "API is healthy".

### Try it with the sample

```powershell
Compress-Archive -Path samples\payroll\* -DestinationPath data\payroll.zip -Force
```

Open **Projects**, create a project and upload `data\payroll.zip`. The inventory shows 6 files and 78 lines: 2 COBOL programs, 1 copybook, 1 JCL, 1 SQL and 1 other.

After getting a newer version of the code, run `pip install -e ".[dev]"` and `alembic upgrade head` again.

### Step 6: Set up local AI

```powershell
ollama pull qwen2.5-coder:3b
```

This is the default model, about 2 GB. To use another one, put its name in `LLM_MODEL` in `.env` and restart the API and the worker.

## 4. Configuration

These settings go in `.env`. Never commit that file.

| Setting | Example | Purpose |
|---|---|---|
| `APP_ENV` | `development` | `development` or `production` |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `DATABASE_URL` | `sqlite:///./data/app.db` | Database connection; a relative SQLite path starts at the project root |
| `API_PROXY_TARGET` | `http://127.0.0.1:8000` | Where the frontend development server sends API calls |
| `STORAGE_PATH` | `./data/uploads` | Uploaded source code; a relative path starts at the project root |
| `MAX_UPLOAD_MB` | `200` | Largest ZIP file |
| `MAX_EXTRACTED_MB` | `1000` | Largest total size after extraction |
| `MAX_SOURCE_FILE_MB` | `50` | Largest single file after extraction |
| `MAX_ARCHIVE_FILES` | `20000` | Most entries in one ZIP |
| `SECRET_KEY` | long random value | Signs login sessions (Phase 7) |
| `LLM_PROVIDER` | `ollama` | `ollama` or `anthropic` |
| `LLM_MODEL` | `qwen2.5-coder:3b` | Model used for analysis |
| `LLM_CHUNK_LINES` | `60` | Source lines per AI request; use about `1000` for large cloud models |
| `LLM_TIMEOUT_SECONDS` | `900` | Longest wait for one AI answer |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama address; any other computer counts as external |
| `ANTHROPIC_API_KEY` | empty | Needed only for `anthropic` |

With `LLM_PROVIDER=ollama` and a model that runs locally, source code stays on your machine. With `anthropic`, selected code is sent to an external service. Make sure you have permission from the code's owner first.

### Use PostgreSQL locally

1. Create an empty database.
2. Set `DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/DATABASE` in `.env`. Percent-encode special characters in the password, for example `@` as `%40`.
3. Run `alembic upgrade head` in `backend`, then restart the API and the worker.

Data is not copied from SQLite. Never set `TEST_DATABASE_URL` to this database, because the tests remove all application tables.

### API

Interactive documentation is at <http://localhost:8000/docs>.

| Method and path | Purpose |
|---|---|
| `GET /health` | API and database status |
| `POST /api/projects` | Create a project |
| `GET /api/projects` | List projects |
| `GET /api/projects/{id}` | Project details, totals per language, latest job |
| `DELETE /api/projects/{id}` | Delete a project, its results and its files |
| `POST /api/projects/{id}/upload` | Upload a ZIP (form field `file`) and queue its inventory |
| `GET /api/projects/{id}/files` | File inventory; filter with `language`, page with `limit` and `offset` |
| `PATCH /api/projects/{id}` | Change `local_only` |
| `POST /api/projects/{id}/analysis` | Queue the AI analysis |
| `GET /api/projects/{id}/analysis` | Model, progress, dropped answers, possible misses, tokens and cost |
| `GET /api/projects/{id}/graph` | Dependency graph, cycles and unused candidates |
| `GET /api/projects/{id}/impact?node=` | What depends on a graph node |
| `GET /api/projects/{id}/files/{file_id}/source` | Source lines |
| `GET /api/jobs/{id}` | Job state and progress |
| `POST /api/jobs/{id}/retry` | Run a failed job again |

There is no login until Phase 7. Until then, run the application only on your own machine.

### How far to trust the AI analysis

- Every stored item was checked: the cited line exists and contains the name in the right kind of statement. Answers that fail are dropped and counted.
- The AI can still **miss** things. Lines that look important but have no item are listed as possible misses on the project page.
- New projects are **local only**. Their code is never sent to an external service; both the API and the worker enforce this. If you turn it off, likely passwords and keys are hidden first, but this cannot find every secret.
- Finished files are remembered. A second analysis only processes new or changed files.

### Upload rules

- The whole ZIP is rejected if any entry is unsafe: a path that leaves the project folder, an absolute path, a link, a password, a name that is invalid on Windows, two names that differ only in case, or a size over the limits.
- It must contain at least one COBOL program or copybook. Programs are recognized by extension (`.cbl`, `.cob`, `.cobol`, `.pco`), or by content when the file has no extension, `.txt` or `.src`. Copybooks need `.cpy` or `.copy`.
- Other files are listed too, but never executed. ZIP files inside the ZIP are listed, not opened.
- Source files must be text in ASCII or UTF-8. Convert EBCDIC files first.
- A new upload replaces the old inventory only after it succeeds.

## 5. Tests

End-to-end tests are added in Phase 7. Backend tests use a temporary SQLite database. To test on PostgreSQL, set `TEST_DATABASE_URL` to an **empty** database, because the tests remove their tables afterwards.

```powershell
# Backend, with the virtual environment active
cd backend
ruff check .
ruff format --check .
mypy
pytest
```

```powershell
# Frontend
cd frontend
npm run lint
npm test
npm run build
```

Measure the AI against hand-checked samples. This takes several minutes with a local model and fails when the target is not reached:

```powershell
cd backend
python -m evals.extraction
```

## 6. Deploy to production

Available from Phase 8. The target is one Linux server running Docker Compose. These commands run on that server in Bash.

### Step 1: Prepare the server

- Install Docker Engine with the Compose plugin.
- Point your domain's DNS record to the server.
- Open ports 80 and 443. Keep the database port closed to the internet.

### Step 2: Get the code and configure it

```bash
git clone <repository-url> enterprise-legacy-intelligence
cd enterprise-legacy-intelligence
cp .env.example .env
nano .env
```

Set `APP_ENV=production`, a new `SECRET_KEY`, the PostgreSQL `DATABASE_URL`, the domain and the AI provider. The full list will be in `.env.example`.

### Step 3: Build, migrate and start

```bash
docker compose --env-file .env -f deploy/docker-compose.yml build
docker compose --env-file .env -f deploy/docker-compose.yml run --rm api alembic upgrade head
docker compose --env-file .env -f deploy/docker-compose.yml up -d
```

### Step 4: Verify

```bash
docker compose --env-file .env -f deploy/docker-compose.yml ps
curl https://<your-domain>/health
```

Then sign in, upload a sample project and confirm that its analysis finishes.

## 7. Operate

Available from Phase 8.

- **Update:** back up, check out the new release tag, then repeat Steps 3 and 4.
- **Roll back:** check out the previous tag and rebuild. If the release changed the database, restore the backup as well.
- **Back up:** save both the PostgreSQL database and the uploaded files. Test a restore regularly.
- **Logs:** `docker compose --env-file .env -f deploy/docker-compose.yml logs -f api worker`

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| PowerShell blocks `Activate.ps1` | Run `Set-ExecutionPolicy -Scope Process RemoteSigned`, then try again |
| Port 8000 is in use | Use `uvicorn app.main:app --reload --port 8001`, set `API_PROXY_TARGET=http://127.0.0.1:8001` in `.env` and restart the frontend |
| `npm install` shows `EBADENGINE` warnings | Harmless on Node 22.14, where all checks pass. Node 22.18 or later removes them |
| An upload stays at "Waiting for the worker" | Start the worker (Step 4) |
| A job stays "running" after the worker was killed | Start the worker; it takes the job over within two minutes |
| `no such column` errors after an update | Run `alembic upgrade head` |
| The app still uses the old database after a change to `.env` | An open terminal can hold the old value, which overrides `.env`. Open a new terminal and restart the API and the worker |
| AI analysis cannot connect | Check that Ollama is running with `ollama list` |
