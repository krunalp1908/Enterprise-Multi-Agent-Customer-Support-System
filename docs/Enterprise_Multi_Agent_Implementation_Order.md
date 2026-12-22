# Enterprise Multi-Agent Customer Support System — Implementation Order



## Phase 1 — Project Setup and Database

| Step | File | What to implement |
|---|---|---|
| 1 | `requirements.txt` | Add FastAPI, LangGraph, Bedrock, Pinecone, PostgreSQL, NeMo, and other dependencies. |
| 2 | `.env` | Configure AWS, Pinecone, PostgreSQL, API keys, and the optional local OTLP endpoint. Never commit this file. |
| 3 | `app/config.py` | Load environment variables with Pydantic Settings. |
| 4 | `data/orders.json` | Create sample customer orders. |
| 5 | `data/policies.json` | Create sample refund, shipping, and return policies. |
| 6 | `app/db.py` | Create PostgreSQL tables, seed sample data, and implement database operations. |

**Example:** A customer asks about `ORD-1002`. PostgreSQL returns the order's current status and amount.

## Phase 2 — AWS Bedrock and Pinecone

| Step | File | What to implement |
|---|---|---|
| 7 | `app/services/aws_client.py` | Create the AWS Bedrock client. |
| 8 | `app/services/llm.py` | Configure Amazon Nova Lite to generate AI responses. |
| 9 | `app/services/memory.py` | Configure Pinecone, embeddings, policy retrieval, and semantic memory. |
| 10 | `app/services/facts.py` | Extract customer facts such as names and preferences. |

**Example:** The customer asks, "What is your refund policy?" Pinecone retrieves relevant policy information and Bedrock helps generate the answer.

## Phase 3 — NeMo Guardrails

| Step | File | What to implement |
|---|---|---|
| 11 | `rails/config.yml` | Configure NeMo Guardrails. |
| 12 | `rails/rails.co` | Define conversational safety rules. |
| 13 | `app/services/guardrails.py` | Integrate guardrail checks into the application. |

**Example:** A request to reveal an AWS secret key should be refused. Keep secrets protected at the backend too.

## Phase 4 — LangGraph Multi-Agent System

### Step 14 — `app/agents/workflow.py`

Build the workflow in this order:

1. **Shared state and Supervisor Agent:** Define workflow data and decide which agent should run.
2. **Order Agent:** Retrieve order information from PostgreSQL.
3. **Policy Agent:** Retrieve company policies from Pinecone.
4. **Refund Agent and HITL:** Check refund eligibility and pause when human approval is required.
5. **Answer Agent:** Generate the final customer response.
6. **Graph builder:** Connect nodes using LangGraph edges and conditional routing.

**Example refund flow:**

```text
Customer: "I want a refund for ORD-1002"
           |
           v
     Supervisor Agent
           |
           v
       Order Agent
           |
           v
       Policy Agent
           |
           v
    Refund Agent + HITL
           |
           v
       Answer Agent
           |
           v
         Customer
```

This is an illustrative path. Actual routing depends on the request and refund rules.

## Phase 5 — FastAPI Backend and Observability

| Step | File | What to implement |
|---|---|---|
| 15 | `app/main.py` | Initialize services, connect LangGraph, expose chat endpoints, handle HITL decisions, and connect observability. |

**Example:** The frontend sends a message to `/chat`; FastAPI runs the LangGraph workflow. Use OpenTelemetry to export traces to a local Jaeger instance and inspect agent execution and errors.

## Phase 6 — Frontend Development

| Step | File | What to implement |
|---|---|---|
| 16 | `app/templates/index.html` | Build the customer chat interface. |
| 17 | `app/static/style.css` | Style the chat window and approval panel. |
| 18 | `app/static/app.js` | Call FastAPI, display responses, preserve conversation IDs, and handle HITL buttons. |

**Example:** A customer requests a refund; when LangGraph pauses, the interface shows Approve and Reject controls for a reviewer.



