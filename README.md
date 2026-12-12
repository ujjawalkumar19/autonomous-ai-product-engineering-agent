# Autonomous AI Product & Engineering Agent

This repository is under construction and is not production-ready.

## Implemented

- Organisation-scoped login, issues, conversations and messages through FastAPI.
- React conversation interface, initial PostgreSQL migration and Compose configuration.
- A separately testable prerequisite validator and an experimental LangGraph/LLM extraction graph.
- An initial investigation record and timeline API, a deliberately defective collection fixture, and standalone read-only diagnostic helpers. Investigation execution is not connected to the API.
- An initial product workspace with structured PRD drafts, version history, manual conflict records, review decisions, and local ticket drafts. AI draft suggestions use the configured LLM and are not automatically saved.
- Initial issue ownership, state transitions, in-app follow-ups and notifications, human-attested verification, closure and reopening. A worker polls durable follow-up jobs independently of the browser.

## Setup

Copy `.env.example` to `.env` and replace the password and JWT secret with unique random values. Use a URL-safe database password. Start Docker Desktop, then run `docker compose up --build`. Create the initial organisation and user with `docker compose exec api python -m app.create_user "Organisation name" user@example.com` and retain the printed organisation ID. Open http://localhost:8080 and sign in using that ID, email and password. PostgreSQL data is stored in a Docker volume. These steps have not yet been verified against a running Docker daemon.

For local backend tests: `python -m venv .venv`, `.venv/bin/pip install -r backend/requirements.txt`, then `PYTHONPATH=backend .venv/bin/pytest backend/tests`. The frontend build is `cd frontend && npm install && npm run build`.

## Incomplete

The graph is not connected to the API or UI. Durable LangGraph checkpoints, sourced fact history, correction handling, tool discovery and authorisation, AI decisions and tool audit, full RBAC, rate limiting, evaluation dataset and production security hardening remain to be implemented. The validator is an initial policy, not a complete requirement-gathering engine. No real LLM request, PostgreSQL migration or full Compose journey has been verified. Do not expose this application to untrusted users.

Module 2(C) is also incomplete: its diagnostic helpers, planner, fixture-only repair loop and Docker runner are not wired to an agent, and they do not independently authorise access. The runner is not enabled in the application container and its Docker isolation has not been verified. The repair loop keeps a maximum of two attempts, but has not been exercised with a live model or Docker. Approval records and the investigation UI are available; approvals are not yet bound to a stored artifact or enforced by a publishing workflow, and must not be treated as authorisation to publish. GitHub integration, durable graph state and evaluation are not implemented. Module 2(B) does not exist. The collection fixture deliberately includes a failing regression; see [its README](sandbox_collection/README.md).

Module 2(D) is an initial slice, not an autonomous product manager. The UI edits structured JSON; conflict creation and resolution are currently API-only, and detection is manual. The LLM suggestion has not been tested with a live provider. Knowledge retrieval, dynamic clarification, automatic conflict detection, stakeholder-specific approval policy, GitHub issue creation, workflow recovery and evaluation remain unimplemented. Review checks establish field presence, not truth, completeness of reasoning, or acceptance-criteria quality. PostgreSQL concurrency and end-to-end operation have not been verified; the application is not production-ready.

Module 2(E) is an initial manual ownership workflow, not an autonomous agent. Staff can schedule one pending in-app follow-up per recipient and issue; the worker delivers it transactionally and cancels jobs for closed issues or former owners. It does not yet provide bounded failure retries, escalation, automated blocker detection, GitHub webhooks or reconciliation, or an AI planner. Technical and business verification are staff attestations, not automated checks of deployment, tests or evidence. Requester confirmation is required before closure. Existing issues created before migration have no requester recorded and cannot satisfy requester confirmation without a future migration or reassignment workflow. The worker, PostgreSQL locking, migrations and end-to-end Compose startup have not been tested against a running PostgreSQL/Docker instance. Do not use these controls as production authorization.
