# Autonomous AI Product & Engineering Agent

A local demo of an AI product and engineering assistant. Send a request in the chat; the agent can ask follow-up questions and suggest a provisional route. The demo uses a free local model, so no API key is needed.

**Status:** assignment prototype, not production-ready. AI output requires human review.

## Quick start for assignment reviewers

On macOS or Linux (Windows users can use WSL2), install and start Docker Desktop and ensure Python 3 is available. From a terminal:

```bash
git clone https://github.com/ujjawalkumar19/autonomous-ai-product-engineering-agent.git
cd autonomous-ai-product-engineering-agent
sh demo.sh
```

The first run builds the application and downloads a CPU-only local AI model. This needs internet, several GB of free disk space and may take several minutes; later runs reuse the downloaded model. The script creates `.env.demo` with random local secrets and uses an isolated `agent-review-demo` Compose project and database. It does not overwrite `.env` or the default Compose project's database. App and API listen only on this computer, at ports 18080 and 18000.

Once the containers start, open [http://localhost:18080](http://localhost:18080/). The local demo opens a shared demo chat automatically; no Organisation ID or password is needed. Type a problem or feature request and click **Send**. The agent analyses the message and replies in the conversation. If the model is still loading or a request fails, open **Advanced workspace** and select **Check AI** or retry **Analyse conversation**. Try: “The collection dashboard shows ₹10,000 for yesterday, but payment records total ₹12,000. Please investigate.” If the agent asks a question, answer in the same chat.

This no-login mode is enabled only in the isolated local demo and uses one shared product-manager identity. Anyone with access to the demo can read and modify its data. Do not expose it to a network or use real data. The normal application keeps its existing authenticated organisation login.

Stop the demo without deleting its data using:

```bash
docker compose --project-name agent-review-demo --env-file .env.demo -f compose.yaml -f compose.demo.yaml down
```

The small local model runs without an API key or per-request charge, but its output can be wrong or invented; all diagnosis remains provisional. The demo does not automatically authorise sandbox repairs or GitHub publication. The sandbox worker has Docker socket access and is for trusted local development only; it is not enabled by this quick start. GitHub integration, stronger models and production deployment require separate configuration. Never use real credentials or production data in this demo. See [the evaluation report](docs/evaluation.md) for verified coverage and remaining gaps.

## What to try

- **Report a bug:** “The collection dashboard shows ₹10,000 for yesterday, but payment records total ₹12,000. Please investigate.”
- **Request a feature:** “Agents need a list of pending follow-ups so they can contact customers on time.”
- If the assistant asks a question, reply in the same chat. Open **Advanced workspace** to see classification, evidence, product drafts and investigation controls.

## What works and what is limited

The chat saves conversations in PostgreSQL, uses LangGraph to identify gaps, and can route requests to product or investigation workflows. Product drafts, approvals, issue ownership and knowledge search are available in the advanced workspace. A separate authenticated application mode is also available.

The local model is small and may be slow or produce incorrect answers. The default demo does not enable autonomous code repair or publish to GitHub. Fixture-only repair requires an explicitly configured sandbox and human approval. A real GitHub PR and end-to-end live autonomous repair have not been verified. The demo is for local evaluation and must not be exposed to the internet or used with real sensitive data.

## Tests and technical details

- Latest full backend run: **81 passed, 9 skipped**.
- Frontend TypeScript check and production build passed.
- Four PostgreSQL product, routing, conflict and duplicate checks passed with controlled model responses.
- A real local-model chat was tested in the browser and returned a follow-up question.

See [evaluation results](docs/evaluation.md) and [architecture and operating details](docs/application-details.md) for commands, security boundaries and current limitations.
