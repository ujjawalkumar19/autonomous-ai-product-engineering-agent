# Decisions and status

- A modular monolith keeps HTTP, persistence and requirement policy in one backend. The deterministic policy has no dependency on the LLM provider.
- Organisation IDs are enforced in conversation queries. The current schema and endpoints are an initial foundation; complete RBAC and additional defence-in-depth are outstanding.
- The LLM graph is experimental and deliberately not connected to user requests until durable state, provenance and safe failure handling are implemented.
- Prerequisites describe readiness for a next action, not proof of a root cause. Hypotheses cannot satisfy prerequisites.
- Investigation tools are currently standalone, read-only helpers and must not be exposed without server-side resource authorisation. Planner proposals cannot execute actions, and must pass a backend allowlist and retry check. There is no autonomous investigation runtime yet.
- The collection fixture deliberately retains a failing regression test; it is separated from the platform test suite so the failure remains observable.
- Approval records are immutable after a decision and require a different engineer or admin from the requester. They currently store a supplied digest, not a verified artifact reference, and do not authorise any external action.
- The experimental repair loop is fixture-specific. Passing its regression test is evidence only, not proof of a safe patch or authorisation to publish. The sandbox has no host mounts or network, but remains unverified with a live Docker daemon and is not exposed through the application.
- Product documents use append-only content versions and optimistic version checks; a new version returns an approved document to draft. A different product manager or admin must review. Recorded conflicts block submission until resolved and a subsequent version is created. These role rules are provisional and do not establish a stakeholder-specific decision authority.
- Engineering handoffs are local drafts derived from approved requirements. They are not external tickets. LLM output is a suggestion, and no claim in it is automatically treated as verified evidence.
- Issue closure requires technical and business attestations plus requester confirmation in the current verification cycle. A failed check or unresolved requester response reopens the issue and advances the cycle, so earlier evidence cannot close a later attempt. These records do not independently verify deployments or external systems.
- Follow-up jobs and in-app delivery are committed in a single database transaction; workers use row locking with skip-locked semantics on PostgreSQL. The current scheduler only executes explicitly scheduled reminders, with no autonomous planning or bounded retry policy.
