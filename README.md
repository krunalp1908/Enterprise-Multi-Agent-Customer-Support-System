# Enterprise Multi-Agent Customer Support System

A teaching/demo application that answers e-commerce support questions using order data and company policies. A FastAPI backend coordinates a LangGraph workflow, PostgreSQL stores transactional state, Amazon Bedrock provides responses and embeddings, Pinecone retrieves policy documents, NeMo Guardrails checks conversational safety, and OpenTelemetry exports traces to a local Jaeger instance.

The repository also contains a browser-based customer chat and reviewer interface. This is a development/demo system, not a production payment or identity platform: refund approval records a decision but does not send money, and the API keys are shared secrets rather than per-customer authentication.

## Contents

- [Features](#features)
- [Architecture and request flow](#architecture-and-request-flow)
- [Repository layout](#repository-layout)
- [Technology choices](#technology-choices)
- [Requirements](#requirements)
- [Configuration](#configuration)
- [Run locally](#run-locally)
- [Run Jaeger tracing](#run-jaeger-tracing)
- [Use the application](#use-the-application)
- [HTTP API](#http-api)
- [Database and seed data](#database-and-seed-data)
- [Policies, embeddings, and memory](#policies-embeddings-and-memory)
- [Refund review and limitations](#refund-review-and-limitations)
- [Tests](#tests)
- [Troubleshooting and development history](#troubleshooting-and-development-history)
- [Security and production considerations](#security-and-production-considerations)
- [Related documentation](#related-documentation)

## Features

- **Order support:** retrieves status and order details from PostgreSQL.
- **Policy Q&A:** embeds company policy documents with Amazon Titan Embeddings and retrieves relevant documents from Pinecone.
- **Multi-agent workflow:** a supervisor routes requests to order, policy, refund, or general-response agents.
- **Human-in-the-loop (HITL) refund decisions:** a refund request pauses the LangGraph workflow until a reviewer approves or rejects it.
- **Persistent conversations and workflow state:** messages, events, refund requests, and LangGraph checkpoints are stored in PostgreSQL.
- **Conversational guardrails:** NeMo Guardrails checks customer input and generated responses for requests to reveal protected information or override safety rules.
- **Customer facts and semantic memory services:** standalone modules can extract supported facts and store/retrieve thread-scoped vectors. They are **not currently called by the chat workflow or exposed by a chat API endpoint**.
- **Observability:** OpenTelemetry creates API and agent spans and exports them over OTLP/HTTP to Jaeger.
- **Browser interface:** responsive chat, recent conversations, service health, credential settings, and a reviewer panel.

## Architecture and request flow

![Enterprise Multi-Agent Support architecture diagram](./app/static/support-system-architecture.svg)

```text
Browser
  |  GET /, /static/*
  |  POST /chat                 X-API-Key
  |  GET /chat/{thread}/history X-API-Key
  |  GET/POST refund review     X-Reviewer-Key
  v
FastAPI (app/main.py)
  |
  +-- PostgreSQL: orders, policies, messages, events, refund_requests
  +-- LangGraph: persistent workflow checkpoint / human pause
  |     |
  |     +-- Supervisor -> Order -> Answer
  |     +-- Supervisor -> Policy -> Answer
  |     +-- Supervisor -> Order -> Policy -> Refund/HITL -> Answer
  |     +-- Supervisor -> Answer (general requests)
  |
  +-- Amazon Bedrock: Nova Lite responses and Titan embeddings
  +-- Pinecone: policy vectors and thread-namespaced semantic memory
  +-- NeMo Guardrails: input/output safety checks when enabled
  +-- OpenTelemetry OTLP/HTTP -> Jaeger
```

<details>
<summary>Explore the main architecture components</summary>

- **FastAPI** serves the browser app and authenticated chat, history, and refund-review routes.
- **LangGraph** routes each request through the supervisor and relevant agents, persisting workflow state in PostgreSQL.
- **PostgreSQL** stores orders, policies, messages, events, refund requests, and workflow checkpoints.
- **Pinecone** retrieves company policy vectors. Customer fact and semantic-memory services exist separately but are not connected to the chat workflow.
- **Amazon Bedrock** supplies response generation and embedding models; **NeMo Guardrails** checks input/output when enabled.
- **OpenTelemetry and Jaeger** provide local request and workflow tracing.

</details>

### Workflow routing

The supervisor currently uses a keyword and order-ID heuristic:

| Route | Current trigger examples | Workflow |
|---|---|---|
| `policy` | “policy”, “policies”, “rules”, “return window”, “eligibility” | Retrieve matching policies, then answer |
| `refund` | “refund”, “return”, “cancel”, “replace” | Look up order, retrieve policies, then check/refuse/request human review |
| `order` | `ORD-<digits>`, “order”, “track”, “delivery”, “shipping”, “shipment” | Look up order, then answer |
| `general` | Anything not matched above | Generate a general response |

This is intentionally simple routing, not a general natural-language intent classifier. The same words can therefore select a different route than a person expects; see [Known behavior and limitations](#known-behavior-and-limitations).

The answer agent receives the current request, recent conversation context, and verified order/policy/refund state. Conversation history is treated as untrusted reference context, not as authoritative order or policy data.

## Repository layout

```text
.
|-- app/
|   |-- agents/
|   |   `-- workflow.py             LangGraph state, agents, routing, PostgreSQL checkpointer
|   |-- services/
|   |   |-- aws_client.py           Cached boto3 Bedrock Runtime client
|   |   |-- facts.py                Customer fact extraction
|   |   |-- guardrails.py           NeMo Guardrails setup and response handling
|   |   |-- llm.py                  Bedrock response generation
|   |   `-- memory.py               Pinecone index, embeddings, policy RAG, semantic memory
|   |-- static/
|   |   |-- app.js                 Browser API calls, chat state, and reviewer interactions
|   |   `-- style.css              Responsive interface styling
|   |-- templates/
|   |   `-- index.html             Customer chat and reviewer interface
|   |-- config.py                 Pydantic environment settings
|   |-- db.py                     PostgreSQL schema, seeds, and persistence helpers
|   |-- main.py                   FastAPI routes and application lifespan
|   `-- observability.py          OpenTelemetry provider and safe span decorator
|-- data/
|   |-- orders.json               Synthetic order seed data
|   `-- policies.json             Policy seed data
|-- rails/
|   |-- config.yml                NeMo Guardrails configuration
|   |-- prompts.yml               Guardrail self-check prompts
|   `-- rails.co                  Confidential-information refusal flow
|-- tests/                        Unit, API, workflow, and PostgreSQL tests
|-- compose.yaml                  Local Jaeger all-in-one service
|-- pyproject.toml                Project metadata and uv dependencies
|-- requirements.txt              pip dependency list
`-- uv.lock                       Resolved dependency versions
```

## Technology choices

| Component | Purpose |
|---|---|
| Python 3.13+ | Application runtime (`.python-version` selects 3.13) |
| FastAPI / Uvicorn | HTTP API and local web server |
| PostgreSQL / psycopg | Transactional source of truth and LangGraph checkpoint persistence |
| LangGraph | Agent state, conditional routing, and durable human-review pauses |
| Amazon Bedrock / boto3 | Amazon Nova Lite responses and Amazon Titan Text Embeddings V2 |
| Pinecone | Vector search for policy retrieval and thread-scoped semantic memory |
| NeMo Guardrails | Checks for unsafe inputs and outputs |
| OpenTelemetry / Jaeger | Open-source tracing; OTLP/HTTP export to local Jaeger |
| `uv` | Dependency and lockfile management |

## Requirements

1. Python 3.13 or newer.
2. [`uv`](https://docs.astral.sh/uv/) or pip.
3. A PostgreSQL database with TLS/SSL enabled. Both `db.connect()` and the LangGraph checkpointer require SSL.
4. AWS credentials with access to the configured Bedrock models in the selected AWS region.
5. A Pinecone API key and permission to use/create the configured index.
6. Docker Desktop with its engine running if you want local Jaeger tracing.

Bedrock model calls and embedding generation may incur AWS charges. Pinecone usage is subject to the account’s plan and limits. Jaeger itself is open-source and runs locally.

## Configuration

Create a local `.env` in the repository root. `.env` is ignored by Git; never commit it or paste real values into issues or documentation.

```dotenv
# AWS Bedrock. You can instead use the normal AWS credential chain and omit
# the explicit access key, secret, and session-token settings.
AWS_REGION=us-east-1
AWS_ACCESS_KEY_ID=replace-with-your-access-key
AWS_SECRET_ACCESS_KEY=replace-with-your-secret-key
# Optional for temporary AWS credentials:
# AWS_SESSION_TOKEN=replace-with-your-session-token

# Bedrock model IDs. These are the project defaults.
BEDROCK_CHAT_MODEL=amazon.nova-lite-v1:0
BEDROCK_EMBED_MODEL=amazon.titan-embed-text-v2:0

# PostgreSQL URLs. DATABASE_URL is used by the running application.
DATABASE_URL=postgresql://user:password@host:5432/support
# TEST_DATABASE_URL is used only by the integration tests.
TEST_DATABASE_URL=postgresql://user:password@host:5432/support_test

# Pinecone
PINECONE_API_KEY=replace-with-your-pinecone-key
PINECONE_INDEX=enterprise-multi-agent
PINECONE_CLOUD=aws
PINECONE_REGION=us-east-1

# Shared API credentials. Use distinct, long random values.
CHAT_API_KEY=replace-with-a-long-random-chat-key
REVIEWER_API_KEY=replace-with-a-different-long-random-reviewer-key

# NeMo is enabled by default.
ENABLE_NEMO=true

# Optional OpenTelemetry export to the local Jaeger container.
OTEL_SERVICE_NAME=enterprise-multi-agent
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
```

### Settings reference

| Variable | Default | Required/use |
|---|---|---|
| `AWS_REGION` | `us-east-1` | Bedrock region |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | empty | Optional as a pair; otherwise boto3 uses the default AWS credential chain |
| `AWS_SESSION_TOKEN` | empty | Optional; requires the explicit access-key pair |
| `BEDROCK_CHAT_MODEL` | `amazon.nova-lite-v1:0` | Chat model |
| `BEDROCK_EMBED_MODEL` | `amazon.titan-embed-text-v2:0` | Embedding model |
| `DATABASE_URL` | empty | Required by the running application; use a test database when testing |
| `TEST_DATABASE_URL` | empty | Used by PostgreSQL integration tests |
| `PINECONE_API_KEY` | empty | Required for policy indexing and retrieval |
| `PINECONE_INDEX` | `enterprise-multi-agent` | Index name; the application creates it if absent |
| `PINECONE_CLOUD` | `aws` | Serverless index cloud |
| `PINECONE_REGION` | `us-east-1` | Serverless index region |
| `CHAT_API_KEY` | empty | Required for `/chat` and chat-history access |
| `REVIEWER_API_KEY` | empty | Required for refund-review details and decisions |
| `ENABLE_NEMO` | `true` | Enables NeMo input/output guardrails |
| `OTEL_SERVICE_NAME` | `enterprise-multi-agent` | Jaeger service name |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | empty | Optional OTLP/HTTP base endpoint; Jaeger uses `http://localhost:4318` |
| `OTEL_SDK_DISABLED` | unset | Set to `true` to disable OpenTelemetry tracing |

Pydantic Settings reads these values from the process environment and `.env`. The integration test module reads `TEST_DATABASE_URL` directly from the process environment, so use the [dotenv-aware test command](#run-the-postgresql-integration-tests) if the value exists only in `.env`.

`ENABLE_NEMO=false` switches response generation to a direct Bedrock Converse call without NeMo input/output checks. Keep it enabled for normal support use; disable it only for isolated debugging.

## Run locally

From the repository root in PowerShell:

```powershell
uv sync
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Alternatively, install with pip:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The application starts by:

1. Creating PostgreSQL tables and inserting any missing seed rows.
2. Embedding/upserting policy documents into Pinecone.
3. Opening the PostgreSQL-backed LangGraph checkpointer.
4. Building the workflow and serving the API/frontend.

Startup therefore requires working `DATABASE_URL`, Bedrock access, and Pinecone configuration. The web interface is at `http://127.0.0.1:8000/`; health is at `http://127.0.0.1:8000/health`.

> **Testing safety:** the app uses `DATABASE_URL`, not `TEST_DATABASE_URL`. Before starting it for manual tests, point `DATABASE_URL` at a disposable test database. Do not assume setting `TEST_DATABASE_URL` redirects the application away from another database.

## Run Jaeger tracing

Start Docker Desktop, wait for its engine to be ready, then run:

```powershell
docker compose up -d jaeger
docker compose ps
```

With `OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318` configured, start or restart the app. Open [Jaeger](http://localhost:16686), select the `enterprise-multi-agent` service, and click **Find Traces**. Useful operations include:

- `customer_support.http_chat`
- `customer_support.http_chat_history`
- `customer_support.http_refund_review`
- `customer_support.http_refund_decision`
- `customer_support.supervisor`
- `customer_support.order_agent`
- `customer_support.policy_agent`
- `customer_support.refund_agent`
- `customer_support.answer_agent`

Spans include operation names, the selected support route, and exception type/status. They do not attach request messages, prompts, credentials, or exception text. Jaeger’s configured all-in-one storage is in-memory; traces are lost when the Jaeger container is recreated.

Stop Jaeger when you no longer need it:

```powershell
docker compose down
```

If `OTEL_EXPORTER_OTLP_ENDPOINT` is unset, the app does not export traces. Set `OTEL_SDK_DISABLED=true` to explicitly disable the SDK.

## Use the application

1. Open `http://127.0.0.1:8000/`.
2. Open **API settings** and enter the server-configured `CHAT_API_KEY`; enter `REVIEWER_API_KEY` only if you will use the reviewer panel.
3. Start a conversation. Include the synthetic order ID for order or refund questions.
4. For a refund request, note the conversation ID and review request ID. The chat displays a safe “submitted for human review” acknowledgement.
5. In **Human review**, load the request and choose Approve or Decline.

The browser holds API keys in JavaScript memory for the current tab only; keys are not saved to `localStorage` or `sessionStorage`. Conversation IDs and pending-review references are kept in `sessionStorage` so navigation can be restored for that browser session. Conversation messages themselves are persisted in PostgreSQL.

The sidebar keeps up to 12 recent conversation IDs, and the pending-review list keeps up to 10 review references. The backend history endpoint defaults to 50 messages per request; the workflow passes up to 12 recent messages to the answer agent.

### Synthetic order examples

| Order | Status | Amount | Delivery |
|---|---|---:|---|
| `ORD-1001` | Delivered | 49.99 | 12 days ago |
| `ORD-1002` | Delayed | 129.00 | Not delivered |
| `ORD-1003` | In transit | 35.50 | Not delivered |
| `ORD-1004` | Delivered | 249.00 | 4 days ago |
| `ORD-1005` | Cancelled | 75.00 | Not delivered |
| `ORD-1006` | Delayed | 399.00 | Not delivered |
| `ORD-1007` | Delivered | 19.99 | 45 days ago |
| `ORD-1008` | Processing | 89.00 | Not delivered |
| `ORD-1009` | Delivered | 150.00 | 2 days ago |
| `ORD-1010` | Lost in transit | 210.00 | Not delivered |

All seed orders are synthetic examples. Do not use these sample records to represent real customers.

## HTTP API

The browser UI and API are served from the same FastAPI origin. The routes below are the current API paths; there is no `/api` prefix.

| Method/path | Authentication | Purpose |
|---|---|---|
| `GET /` | None | Serve the customer-support UI |
| `GET /static/{asset}` | None | Serve frontend assets |
| `GET /health` | None | Check workflow initialization and PostgreSQL connectivity |
| `POST /chat` | `X-API-Key` | Submit a message or continue a conversation |
| `GET /chat/{thread_id}/history?limit=50` | `X-API-Key` | Read persisted user/assistant messages; `limit` is 1–100 |
| `GET /chat/{thread_id}/refunds/{request_id}` | `X-Reviewer-Key` | Read details for a matching pending review |
| `POST /chat/{thread_id}/refunds/{request_id}/decision` | `X-Reviewer-Key` | Resume the workflow with a human decision |

### `POST /chat`

Request:

```json
{
  "message": "Where is order ORD-1002?",
  "thread_id": "optional-existing-conversation-id"
}
```

`thread_id` may be omitted to create a new conversation. Messages are trimmed, must contain 1–4,000 characters, and unknown request fields are rejected.

Completed response:

```json
{
  "thread_id": "conversation-id",
  "status": "completed",
  "response": "The generated customer-facing answer.",
  "route": "order",
  "review_request_id": null
}
```

When a refund needs review, the response has `status: "awaiting_human_review"` and a `review_request_id`. A customer cannot continue that thread until the reviewer resolves the pending request; the API returns `409 Conflict`.

### Reviewer decision

`POST /chat/{thread_id}/refunds/{request_id}/decision` body:

```json
{
  "approved": true
}
```

The decision resumes the matching LangGraph interrupt. A request ID that does not match an active interrupt returns `409 Conflict`.

### Common API errors

| HTTP status | Meaning |
|---|---|
| `401` | Missing/incorrect `X-API-Key` or `X-Reviewer-Key` |
| `409` | A chat thread has unresolved review, or there is no matching pending review |
| `422` | Invalid request body, blank message, overlong message, or invalid query parameter |
| `503` | Required API key is not configured, workflow is unavailable, or database health check failed |

The health endpoint does not validate AWS or Pinecone independently. Those integrations are exercised during startup when the policy index is prepared.

## Database and seed data

PostgreSQL is the transactional source of truth. `app/db.py` creates tables with `CREATE TABLE IF NOT EXISTS` and seeds orders and policies with `ON CONFLICT DO NOTHING`.

| Table | Contents |
|---|---|
| `orders` | Order ID, customer, status, amount, delivery state/age, category, and refund flag |
| `policies` | Policy ID, title, and current policy text |
| `messages` | Conversation messages (`user` and `assistant`) |
| `events` | Refund-review request/decision events |
| `refund_requests` | Pending and decided refund requests, amount, timestamps, outcome |
| `memory_facts` | Thread-scoped extracted facts |
| LangGraph checkpoint tables | Workflow state used to pause and resume HITL requests |

The pending-request unique partial index prevents duplicate pending refund requests for the same thread/order. Database operations lock refund request and order rows during decision-making; a second decision does not overwrite the first.

**Seed behavior:** if a seeded ID already exists, restart does not overwrite the row with the JSON value. This is intentional for idempotency and means editing a seed JSON file will not update an existing database row. Use a disposable test database for seed experiments.

## Policies, embeddings, and memory

The policy documents in `data/policies.json` cover:

- Refund/return review and non-automatic approvals.
- A 30-calendar-day return window for eligible delivered items.
- Reporting damaged or incorrect deliveries within 7 days.
- Shipping/delivery status, cancellation, refund timing, privacy, and shipping fees.

At startup, policy records are embedded and upserted into Pinecone’s `policies` namespace. If the index does not exist, the service provisions a serverless cosine index using the configured cloud and region. It handles a concurrent create conflict by loading the winning index and rejects an index with a mismatched embedding dimension.

For each policy query, Pinecone selects matching IDs and PostgreSQL supplies the current policy text. PostgreSQL therefore remains the current source for policy content; Pinecone is the retrieval index.

`save_memory`, `retrieve_memories`, and `extract_customer_facts` are implemented in the service layer. They use a thread-specific Pinecone namespace and persist fact values in `memory_facts`. **They are not presently invoked from `/chat`, added as workflow nodes, or exposed by dedicated HTTP routes**, so the chat UI does not automatically remember extracted preferences.

## Refund review and limitations

1. A refund request looks up the order and relevant policy.
2. The refund agent creates a pending request and pauses the graph using LangGraph’s interrupt/checkpointer.
3. The customer receives only a safe acknowledgement; reviewer details are available through reviewer-authenticated routes.
4. Approval or rejection resumes the graph and records a decision.

The current demo never calls a payment provider. Approving an eligible, undelivered order marks it `Refund approved` in PostgreSQL; it does **not** transfer money. Rejections leave the order unrefunded. Already-refunded orders cannot be refunded again. Delivered orders are labelled `return_review`; approving the initial request produces `needs_return_review` and does not mark the order refunded.

### Known behavior and limitations

- The supervisor is keyword-based. In the latest live test, “What should I do if my item arrived damaged?” routed as `general` rather than `policy`; the generated response may therefore omit the policy’s 7-day requirement. Use explicit policy wording to reliably exercise the policy route while routing remains heuristic.
- The latest live test of “When will the money arrive after a refund?” began with an unrelated refusal about internal processes/credentials before explaining the demo policy. This is a NeMo/model response-quality false positive.
- The app was live-tested with 18 ordinary prompts and three temporary refund-review cycles. Approval, rejection, delivered return review, invalid authentication, history, and pending-thread blocking worked. Temporary records were removed afterward.
- Conversation history is passed to the answer model, but the workflow does not reconstruct order facts from prior messages. Include the order ID in each order/refund request.
- `CHAT_API_KEY` and `REVIEWER_API_KEY` are shared application credentials, not user identities or tenant authorization.
- Pinecone policy indexing is cached for the process lifetime. Restart the app after changing model/index configuration.
- The demo does not include payment-provider integration, customer login/authorization, reviewer identity/audit identity, schema migration tooling, or a memory/facts chat API.

## Tests

The project uses `unittest`.

Run the regular suite:

```powershell
uv run python -m unittest discover -s tests
```

This suite includes service, workflow, API, guardrails, fact extraction, semantic memory, and observability tests. Five PostgreSQL integration tests are skipped unless `TEST_DATABASE_URL` is present in the process environment.

### Run the PostgreSQL integration tests

If `TEST_DATABASE_URL` is stored only in `.env`, load it before unittest imports the test module:

```powershell
uv run python -c "from dotenv import load_dotenv; import unittest; load_dotenv('.env', override=True); suite = unittest.defaultTestLoader.loadTestsFromName('tests.test_db_integration'); result = unittest.TextTestRunner().run(suite); raise SystemExit(not result.wasSuccessful())"
```

Run the entire suite with the `.env` values available to tests:

```powershell
uv run python -c "from dotenv import load_dotenv; import unittest; load_dotenv('.env', override=True); suite = unittest.defaultTestLoader.discover('tests'); result = unittest.TextTestRunner().run(suite); raise SystemExit(not result.wasSuccessful())"
```

The integration tests create temporary orders/messages/refund requests and clean them up. They use `TEST_DATABASE_URL`, not the app’s `DATABASE_URL`.

## CI/CD deployment

The [GitHub Actions workflow](.github/workflows/workflows.yaml) runs the unit/API/workflow tests and builds the Docker image on pull requests and pushes to `main` or `master`. Pushes to either branch (and manual runs on either branch) publish an immutable image tagged with the commit SHA, workflow run ID, and attempt number to Amazon ECR, then deploy that exact image to the EC2 self-hosted runner. Unique tags support immutable ECR repositories and workflow reruns. Deployment checks `/health` and restores the previous container image if the new container fails to start or become healthy.

Configure these GitHub repository settings:

- **Variable `AWS_REGION`**: region containing the ECR repository.
- **Variable `ECR_REPOSITORY`**: existing ECR repository name.
- **Secret `AWS_ROLE_ARN`**: IAM role for GitHub Actions to assume through GitHub OIDC. Its trust policy should be restricted to this repository and the `main` and/or `master` branch used for deployments; grant it permission to push images to the ECR repository.

The EC2 host must have a running GitHub Actions self-hosted runner labeled `self-hosted`, `linux`, `x64`, and `ec2`, plus Docker, AWS CLI, and `curl`. Attach an instance profile that permits ECR image pulls. Create `/etc/enterprise-multi-agent/.env` on the host with the application settings described above and restrict it to the deployment user. The container listens on port `8000`; configure network access and TLS termination appropriate to your environment.

Most recently verified during development:

- Full unit/API/workflow suite: 57 tests, no failures; five database tests skipped in the normal process-environment run.
- PostgreSQL integration suite: all five tests passed when `.env` was loaded.
- Live FastAPI test against the test database: frontend assets, health, authentication, 18 customer questions, refund approval/rejection/return-review flows, history, and Jaeger traces verified.
- Jaeger stored the API and workflow spans; the tested customer message was not present in trace data.

## Troubleshooting and development history

### Five database tests show as skipped

`tests/test_db_integration.py` reads `os.environ["TEST_DATABASE_URL"]` at import time. Pydantic Settings loading `.env` for the app does not automatically add that value to the process environment. Use the dotenv-aware command above, or set `TEST_DATABASE_URL` in the shell before starting unittest.

### The app fails during startup

The lifespan initializes PostgreSQL, embeds/indexes policies, opens the PostgreSQL checkpointer, and builds the graph. Check these values without sharing their contents:

- `DATABASE_URL` points to a reachable PostgreSQL database with SSL enabled.
- `AWS_REGION` is valid and the account can invoke the configured Bedrock chat and embedding models.
- If explicit AWS credentials are used, both `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` must be set; a session token requires that pair.
- `PINECONE_API_KEY` is set and allowed to use/create the index.
- The existing Pinecone index dimension matches the configured embedding model.

`DATABASE_URL` is required for the app even when `TEST_DATABASE_URL` is set.

### Chat or reviewer requests return `503` or `401`

- `503` means the corresponding server key is unset, or workflow/database services are unavailable.
- `401` means the header is absent or does not match the configured value.
- Chat/history use `X-API-Key`; refund detail/decision routes use `X-Reviewer-Key`.
- Set two different random key values in `.env`, then enter the matching keys in the browser’s API settings.

### Jaeger exporter cannot connect

The earlier error `failed to connect to the docker API ... dockerDesktopLinuxEngine` meant Docker Desktop was not running. Start Docker Desktop, wait until its engine is ready, then run `docker compose up -d jaeger`. Confirm the container is up with `docker compose ps`. The app sends OTLP/HTTP to port `4318`; the UI is on port `16686`.

The Rius trial later required payment, so Rius instrumentation and dependencies were removed. OpenTelemetry plus self-hosted Jaeger replaced it; no Rius API key is required.

### An answer routes unexpectedly or guardrails refuse a normal question

Routing uses the heuristic table above, and NeMo Guardrails can sometimes over-refuse. Check the returned `route`, inspect its agent spans in Jaeger, and phrase policy questions explicitly (for example, “What does the damaged-item policy say?”). The damaged-item routing and refund-timing false refusal observed in live tests are known quality issues, not infrastructure failures.

### A change to seed JSON does not change existing database records

Seed inserts are idempotent and do not overwrite IDs already in PostgreSQL. Update a disposable test database deliberately or use a new test record; do not reset a production database to refresh sample data.

## Security and production considerations

- Never commit `.env`, paste credentials into chat, or include real secrets in test prompts.
- Use HTTPS and a secret manager for deployed environments. Rotate credentials if they may have been exposed.
- The browser sends the shared chat key in requests, so a browser user can inspect it. This scheme is only suitable for local/trusted demos. Public deployments need proper customer identity, authorization, rate limiting, and reviewer roles (for example, an authenticated gateway/JWT).
- The reviewer key grants access to refund details and decisions; protect it more strictly than the chat key.
- Synthetic order IDs are not customer authorization. Production must verify the authenticated customer owns the requested order.
- Use a separate, disposable PostgreSQL database for integration/manual refund tests.
- No real payments are processed; do not tell customers that funds were transferred.
- Jaeger ports in `compose.yaml` bind to `127.0.0.1`; do not expose the unauthenticated local tracing UI/receiver publicly.
- Traces avoid prompts, messages, credentials, and exception text, but traces still reveal operation names/timing and should be treated as operational data.

## Related documentation

- [Detailed project guide](docs/Enterprise_Multi_Agent_Customer_Support_Doc.md)
- [Implementation order](docs/Enterprise_Multi_Agent_Implementation_Order.md)