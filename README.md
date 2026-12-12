# Autonomous AI Product & Engineering Agent

This repository is under construction and is not production-ready.

## Implemented

- Organisation-scoped login, issues, conversations and messages through FastAPI.
- React conversation interface, initial PostgreSQL migration and Compose configuration.
- A separately testable prerequisite validator and an experimental LangGraph/LLM extraction graph.

## Setup

Copy `.env.example` to `.env` and replace the password and JWT secret with unique random values. Use a URL-safe database password. Start Docker Desktop, then run `docker compose up --build`. Create the initial organisation and user with `docker compose exec api python -m app.create_user "Organisation name" user@example.com` and retain the printed organisation ID. Open http://localhost:8080 and sign in using that ID, email and password. PostgreSQL data is stored in a Docker volume. These steps have not yet been verified against a running Docker daemon.

For local backend tests: `python -m venv .venv`, `.venv/bin/pip install -r backend/requirements.txt`, then `PYTHONPATH=backend .venv/bin/pytest backend/tests`. The frontend build is `cd frontend && npm install && npm run build`.

## Incomplete

The graph is not connected to the API or UI. Durable LangGraph checkpoints, sourced fact history, correction handling, tool discovery and authorisation, AI decisions and tool audit, full RBAC, rate limiting, evaluation dataset and production security hardening remain to be implemented. The validator is an initial policy, not a complete requirement-gathering engine. No real LLM request, PostgreSQL migration or full Compose journey has been verified. Do not expose this application to untrusted users.
