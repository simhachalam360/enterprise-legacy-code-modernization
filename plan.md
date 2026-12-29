# Enterprise Legacy Code Modernization Intelligence: Plan

This file is the source of truth for scope, status and decisions. It is updated in the same change as the work it describes (rule in `CLAUDE.md`).

## Current status

| | |
|---|---|
| Last updated | 2026-12-26 |
| Current phase | Phase 3: AI extraction and dependency graph (done on the samples; CI check of Phase 1 still open) |
| Working today | Create projects, upload a ZIP safely, background worker, file inventory with language, line count and SHA-256, in the API and on the web page; AI extraction of COBOL facts with a local model, dependency graph, impact analysis, source viewer |
| Next step | Push to GitHub and confirm CI passes, including on PostgreSQL; test Phase 3 with a larger codebase; then start Phase 4 |

## 1. Problem and goal

Companies run critical systems in old code that few people understand. Changing it is risky because the business rules and dependencies are not written down.

The application uses generative AI to analyze a legacy COBOL codebase and answer four questions, each backed by the exact file and lines:

1. **What is in it?** Programs, classes, tables, jobs, size and complexity.
2. **How does it connect?** Calls, includes, and data reads and writes; what breaks if X changes.
3. **What does it do?** Plain-language explanations and extracted business rules.
4. **How should we modernize it?** Risk scores, a recommended approach per module, and a migration order.

### Users

| User | Needs |
|---|---|
| Architect | Dependency map, risk view, migration roadmap |
| Developer | Code explanation, impact analysis, conversion drafts |
| Business analyst | Business rules in plain language, to review and approve |
| Manager | Portfolio summary, progress, exportable report |

### Not in version 1

- Fully automatic conversion of whole systems. Output is a draft for human review.
- Running or compiling uploaded code.
- Java, as a language to analyze or as a conversion target.
- Editing the customer's repository.
- Billing, or many customer organizations in one installation.

## 2. Features

| ID | Feature | Phase |
|---|---|---|
| F1 | Create a project and upload a ZIP of source code | 2 |
| F2 | Inventory: files, languages, lines | 2 |
| F3 | AI extraction of symbols, relationships and complexity from COBOL | 3 |
| F4 | Interactive dependency graph and impact analysis | 3 |
| F5 | AI explanation of a program, with line citations | 4 |
| F6 | Business rule extraction with approve/reject review | 4 |
| F7 | Ask questions about the codebase, with citations | 4 |
| F8 | Risk score and modernization recommendation per module | 5 |
| F9 | Migration roadmap in dependency order; report export | 5 |
| F10 | Draft conversion (COBOL to Python) with generated tests | 6 |
| F11 | Login, roles, audit log | 7 |
| F12 | Production deployment, backup, monitoring | 8 |

## 3. Architecture

```text
Browser (React)
      |
      v
FastAPI  ------------------>  Database  <------------------  Worker
(projects, results,           (projects, files, symbols,     (scan -> AI extraction
 auth, questions)              edges, rules, jobs, audit)     -> graph -> AI analysis)
      |                                                          |
      +---------------> LLM provider interface <-----------------+
                        (Ollama local | Claude API)
```

Processing flow: upload, safe extraction, language detection, AI extraction of symbols and edges, citation check, graph, AI analysis, human review, report.

**Main rule:** generative AI does all code analysis; there are no language parsers. Ordinary code only prepares the input (unzip, detect language, count lines, split files), checks the AI output and stores it. Every symbol, edge, rule and explanation must cite a file and lines. The application checks that those lines exist and contain the cited name; anything that fails is not shown as a finding. The interface labels results as AI-generated, because this check cannot prove that nothing was missed.

### Technology

| Area | Choice | Reason |
|---|---|---|
| API | Python, FastAPI, Pydantic | Strong AI libraries |
| Database | SQLite in development, PostgreSQL in production | No database install needed to start |
| Data access | SQLAlchemy, Alembic | Same code and migrations for both databases |
| Code analysis | Generative AI with structured (JSON) output, checked against the source | One approach for all code; no parser to maintain |
| Graph | AI-extracted edges in SQL tables, NetworkX for traversal | No separate graph database to run |
| Background jobs | Jobs table plus a worker process | No Redis; jobs survive a restart |
| AI | Provider interface: Ollama or Claude API | Private code can stay on the machine |
| Frontend | React, TypeScript, Vite, React Flow | Good support for interactive graphs |
| Tests | pytest, Vitest, Playwright | Unit, component and end-to-end |
| Deployment | Docker Compose on a Linux server, Caddy for HTTPS | Simple to operate |

### Core data

| Table | Purpose |
|---|---|
| `users`, `audit_log` | Access, and who did what |
| `projects`, `source_files` | Codebase, file path, language, hash, line count |
| `ai_extractions` | Checked AI answer per file: cache, dropped items, possible misses, tokens, cost |
| `symbols` | Program, paragraph, copybook, table; start and end line; model, prompt version |
| `edges` | Calls, performs, includes, reads, writes; source line; resolved or unresolved; model, prompt version |
| `findings` | Explanation or recommendation, citations, model, prompt version |
| `business_rules` | Rule text, citations, review status, reviewer |
| `jobs` | Type, state, progress, error |

## 4. Phases

A phase is finished only when its "Done when" check has been run and passed.

### Phase 0: Planning (done)
- [x] Write `plan.md`, `README.md` and `CLAUDE.md`
- [x] Confirm the open questions

**Done when:** the open questions are answered.

### Phase 1: Foundation (in progress)
- [x] Git repository, `.gitignore`, `.env.example`
- [x] Check that all backend packages install on Python 3.14; otherwise pin an older version
- [x] FastAPI app with settings, logging and `/health`
- [x] SQLAlchemy models and first Alembic migration
- [x] React app with layout and an API connection
- [x] Lint, type checks and tests pass locally
- [ ] The same checks pass in CI on GitHub, on SQLite and PostgreSQL

**Done when:** a new developer follows the README and sees the web page report a healthy API.

### Phase 2: Upload and inventory (done)
- [x] Project create, list and delete
- [x] Safe ZIP upload with size, file-count and path checks
- [x] Jobs table, worker, progress and retry
- [x] Language detection, SHA-256, line counts, inventory screen

**Done when:** a sample ZIP shows the correct inventory, and malicious ZIP tests are rejected.

### Phase 3: AI extraction and dependency graph (done on the samples)
- [x] Provider interface with Ollama and Claude API
- [ ] Claude API checked with a real key (tested only with a stand-in so far)
- [x] Secret redaction before any external call; per-project "local only" setting
- [x] Split large files into numbered chunks that fit the model
- [x] AI extraction of COBOL symbols and edges, including copybooks, as structured output with line numbers
- [x] Citation check; items that fail are dropped and counted; overlooked lines are asked again, then listed as possible misses; unresolved references kept and shown
- [x] AI complexity rating with reasons; cycle and unused-code candidates from the graph
- [x] Result cache by file hash, model and prompt version; usage and cost record
- [x] Graph screen, source viewer, impact analysis

**Done when:** every stored citation passes the check, and extraction meets a target for missed and invented items, agreed at the start of the phase, against a hand-checked list for the sample systems.

**Target:** at most 5% missed and 2% invented, chosen by the project owner. **Result on 2026-12-26** with `qwen2.5-coder:3b` on the development machine: 1 of 49 missed (2.0%), 0 of 48 invented, about 1.5 s per source line. The samples are small, and results on them guided the improvements, so a larger unseen codebase must confirm this.

### Phase 4: AI understanding
- [ ] Context building from the symbol and its graph neighbours
- [ ] Explanations, business rules, question answering, using the Phase 3 citation check
- [ ] Review screen
- [ ] Evaluation set of questions with known answers

**Done when:** every displayed citation points to real lines, and the evaluation set meets a target agreed at the start of the phase.

### Phase 5: Modernization planning
- [ ] Transparent risk score with visible inputs and weights
- [ ] Recommendation per module: keep, rehost, refactor, rewrite, replace or retire
- [ ] Migration waves in dependency order
- [ ] Dashboard; HTML and PDF report

**Done when:** a user can trace any score or recommendation back to its evidence.

### Phase 6: Assisted conversion
- [ ] COBOL-to-Python draft for one selected program
- [ ] Generated tests based on approved business rules
- [ ] Side-by-side view, review notes, download

**Done when:** drafts for the sample programs run and their tests pass in an isolated CI environment.

### Phase 7: Security and quality
- [ ] Login, and roles: admin, analyst, viewer
- [ ] Access check on every project endpoint; audit log
- [ ] Rate limits, dependency scan, security review
- [ ] Load test with a large codebase; Playwright tests of the main flow

**Done when:** permission tests pass and no known high-severity issue is open.

### Phase 8: Deployment
- [ ] Dockerfiles, `docker-compose.yml`, Caddy configuration
- [ ] PostgreSQL in production; migrations run on release
- [ ] CI builds images; documented release and rollback
- [ ] Backup and tested restore; monitoring and alerts

**Done when:** a clean server is deployed using only the README, and a backup is restored successfully.

## 5. Security rules

- Uploaded code is untrusted data. It is never executed by the application.
- ZIP extraction blocks path traversal, links and oversized archives.
- Comments inside code may contain instructions aimed at the AI. They are treated as data, and AI output cannot trigger actions.
- Code goes to an external AI service only if the project allows it.
- Secrets live in environment variables and never in Git or logs.
- Deleting a project deletes its files and derived data.

## 6. Risks

| Risk | Response |
|---|---|
| AI misses or invents symbols and dependencies | Citation check, hand-checked samples, measured error rates, "AI-generated" label |
| AI gives different results on each run | Cache by file hash, model and prompt version; record both with each result |
| Local models are too weak for COBOL extraction | `llama3.2` was; `qwen2.5-coder:3b` reaches the target on the samples. Claude API is opt-in per project |
| Local analysis is slow: about 4 hours for 10,000 lines on the development machine | Finished files are cached; a stopped analysis continues. A stronger machine or Claude API is faster |
| AI gives wrong explanations | Citations, validation, human approval, evaluation set |
| Dynamic calls cannot be resolved | Show them as unresolved; never hide them |
| Every scan needs AI, so large codebases are slow or costly | Background jobs, caching, only changed files re-analyzed, cost shown per project |
| SQLite and PostgreSQL behave differently | Run CI tests on both |
| Mainframe exports use EBCDIC, which is not detected | Documented for now; add conversion when real code needs it |
| Scope grows too large | Finish each phase before starting the next |

## 7. Open questions

None. Answers are in the decision log.

## 8. Decision log

| Date | Decision | Reason |
|---|---|---|
| 2026-12-26 | ~~Parsers provide facts; AI explains them~~ Reversed the same day, see below | Results must be verifiable |
| 2026-12-26 | SQLite for development, PostgreSQL for production | PostgreSQL and Docker are not on the development machine |
| 2026-12-26 | Database-backed job queue instead of Redis | Fewer services to run |
| 2026-12-26 | Graph and symbol lookup before vector search | Simpler; add vectors only if evaluation shows a need |
| 2026-12-26 | Generative AI does all code analysis; no parsers | Project owner's decision. Accepted trade-off: the graph can miss or invent links, and scans cost more |
| 2026-12-26 | No Java; COBOL is the first legacy language (answers Q1) | Project owner's decision |
| 2026-12-26 | Conversion target is Python | Same language and test tools as the backend |
| 2026-12-26 | Source code stays local by default; Claude API is opt-in per project (Q2) | Confirmed by the project owner |
| 2026-12-26 | Deploy to one Linux server (Q3) | Confirmed by the project owner |
| 2026-12-26 | Test with small open-source or self-written samples (Q4) | No real codebase is available; confirmed by the project owner |
| 2026-12-26 | Python 3.14 for the backend | All planned packages install on it |
| 2026-12-26 | TypeScript 6.0 and jsdom 29 instead of the newest versions | typescript-eslint does not support TypeScript 7; newer jsdom needs a newer Node |
| 2026-12-26 | Phase 2 started before CI ran on GitHub | Requested by the project owner, who pushes the code. The backend tests pass locally on SQLite and PostgreSQL 17 |
| 2026-12-26 | One unsafe entry rejects the whole ZIP | Skipping entries would leave a silently incomplete inventory |
| 2026-12-26 | One active job per project, enforced by a database index | Prevents parallel uploads from mixing, on both databases |
| 2026-12-26 | Files that are not COBOL are listed, not rejected | Legacy projects contain scripts and data; nothing uploaded is executed |
| 2026-12-26 | An upload without any COBOL fails | The application analyzes only COBOL |
| 2026-12-26 | PostgreSQL is optional for local development; SQLite stays the default | The project owner uses PostgreSQL locally; the code already supported both |
| 2026-12-26 | Phase 3 uses a local model; target at most 5% missed, 2% invented | Project owner's decision |
| 2026-12-26 | Default model `qwen2.5-coder:3b` | `llama3.2` invented 5 items in a 15-line program and was too slow |
| 2026-12-26 | Ordinary code flags lines that look important but have no item; the AI is asked about them again | Reduced missed items from 20% to 2%. It only points to lines; the AI still decides what they mean, so this is not a parser |
| 2026-12-26 | The app may move a citation by up to 3 lines when name and kind match there | Small models often miscount lines; the moved citation is checked like any other |
| 2026-12-26 | An Ollama address on another computer, and Ollama cloud models, count as external | Code leaves the machine in both cases |
| 2026-12-26 | The complexity rating uses extracted facts, not the code | Works for programs of any size; it is an opinion of the AI, not a measurement |

## 9. Change log

| Date | Change |
|---|---|
| 2026-12-26 | Created the plan, README and project rules |
| 2026-12-26 | Changed to generative AI only: removed parsers and Java, moved AI provider work to Phase 3, set Python as conversion target |
| 2026-12-26 | Finished Phase 0; built the Phase 1 foundation: API, database schema, web page, tests and CI file |
| 2026-12-26 | Built Phase 2: project API, safe ZIP upload, job queue and worker, file inventory, web pages, payroll sample |
| 2026-12-26 | Documented local PostgreSQL setup; no code change was needed |
| 2026-12-26 | Fixed the 500 error on `GET /api/projects`: applied the existing migration 0002 to the local SQLite and PostgreSQL databases |
| 2026-12-26 | Built Phase 3: AI providers, redaction, extraction with checks, cache, dependency graph, impact analysis, source viewer, accuracy test, orders sample; API and worker log their database at startup; full run with the local model passed on the payroll sample |
