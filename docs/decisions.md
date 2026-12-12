# Decisions and status

- A modular monolith keeps HTTP, persistence and requirement policy in one backend. The deterministic policy has no dependency on the LLM provider.
- Organisation IDs are enforced in conversation queries. The current schema and endpoints are an initial foundation; complete RBAC and additional defence-in-depth are outstanding.
- The LLM graph is experimental and deliberately not connected to user requests until durable state, provenance and safe failure handling are implemented.
- Prerequisites describe readiness for a next action, not proof of a root cause. Hypotheses cannot satisfy prerequisites.
- Investigation tools are currently standalone, read-only helpers and must not be exposed without server-side resource authorisation. Planner proposals cannot execute actions, and must pass a backend allowlist and retry check. There is no autonomous investigation runtime yet.
- The collection fixture deliberately retains a failing regression test; it is separated from the platform test suite so the failure remains observable.
