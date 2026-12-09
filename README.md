# Customer Support AI Agent

A reliability-focused AI customer support agent built with Microsoft Foundry, combining autonomous multi-tool orchestration, deterministic business logic, security guardrails, and automated evaluation.


---

## Overview

Hygge Support is an agentic AI application that helps customers investigate orders, track shipments, check product availability, understand store policies, and prepare return requests through a conversational interface.

Rather than relying on predefined workflows, the agent dynamically selects and orchestrates tools based on user intent, conversation context, and intermediate execution results.

**Try it online:** [hygge-customer-support.bowen-dev.dk](https://hygge-customer-support.bowen-dev.dk)



## Live Demo

<p align="center">
  <img src="assets/demo.gif" width="100%" alt="Hygge Support demo: the agent orchestrating tools for a customer request">
</p>


## Key Features

- **Autonomous tool orchestration:** Dynamic selection and orchestration of eight Python function tools and Foundry File Search.
- **Knowledge grounding:** Retrieval of relevant shipping, return, and warranty policies through Foundry File Search.
- **Deterministic business logic:** Critical calculations and business decisions are handled by backend Python functions rather than the LLM.


- **Safety:** Azure Prompt Shields, authorization boundaries, product safety checks, and human confirmation.

- **Automated evaluation:** End-to-end agent evaluation, deterministic scoring, fault injection, and regression testing.

## Tech Stack

| Layer | Technologies |
|---|---|
| Agentic AI | Microsoft Foundry Agent Service, GPT-4.1-mini, Function Calling |
| Knowledge Retrieval | Foundry File Search |
| AI Safety | Azure AI Content Safety, Prompt Shields |
| Backend | Python, FastAPI, Pydantic, HTTPX |
| Database | PostgreSQL, SQLAlchemy 2, Alembic |
| Frontend | React, TypeScript, Vite |
| Evaluation | pytest, Python evaluation runner, JSONL datasets, fault injection |
| Observability | Azure Foundry Azure Monitor, tracing |
| Containerization | Docker, Docker Compose |
| Cloud Hosting | Azure Static Web Apps (frontend), Azure App Service Linux (API), Azure Database for PostgreSQL Flexible Server |
| Infrastructure as Code | Azure Bicep |
| CI/CD | GitHub Actions, OIDC federated login (no stored Azure secrets) |
| Identity & Access | Microsoft Entra ID, Managed Identity (passwordless PostgreSQL, Foundry and Content Safety access) |


## Example Scenarios

| Customer request | Agent capabilities |
|---|---|
| Can I return the coffee machine I bought recently? How much would I get back? | Order discovery, return eligibility, refund calculation, policy retrieval |
| My kettle is defective. Can I get a replacement? If it's out of stock, I'd prefer a refund. | Inventory checking, conditional planning, warranty and return assessment |
| I returned my order last week. Why haven't I received my refund? | Return shipment tracking, refund status, deadline verification |
| I bought two products last month. Which ones are still eligible for return? | Multiple-order investigation and eligibility comparison |
| My order hasn't arrived. Can I cancel it and get a refund? | Shipping status, cancellation eligibility, policy retrieval |
| I ordered a lamp but want to exchange it for another model. How much extra would I need to pay? | Product identification, inventory checking, eligibility and price comparison |

Different business conditions can produce different execution paths for the same customer request.

## Architecture

```mermaid
---
config:
  fontSize: 12
  themeVariables:
    fontSize: 12px
  flowchart:
    nodeSpacing: 18
    rankSpacing: 24
    padding: 8
    diagramPadding: 4
    useMaxWidth: true
---
flowchart TD
    UI[React + TypeScript] --> API[FastAPI]
    API --> Session[Session Auth and Limits]
    Session --> Shield[Azure Prompt Shields]
    Shield -->|Passed| Safety[Product Safety Check]
    Shield -->|Blocked / Unavailable| Safe[Safe Response]
    Safety -->|Safety Concern| Review[Safety Review]
    Safety -->|Continue| Agent[Microsoft Foundry Agent]
    Agent <--> Knowledge[Foundry File Search]
    Agent <--> Executor[Python Tools]
    Knowledge --> Policies[Store Policy Documents]
    Executor --> DB[(PostgreSQL)]
    Executor --> Rules[Business Rules]
    Agent --> Validation[Schema and Business Checks]
    Rules --> Validation
    Validation -->|Missing Search / Invalid JSON: One Retry Each| Agent
    Validation -->|Validated Resolution| UI
    UI -->|User Confirmation| Action[Confirm Action]
    Action -->|Revalidate and Record| DB
```

The architecture separates agent reasoning, business capabilities, security enforcement, and action execution.


## Agent Orchestration

The agent autonomously determines which tools to invoke, how to combine their results, and when sufficient information has been collected.

The system exposes nine modular tools — eight read-only Python function tools and Foundry File Search.


### Available Tools

| Tool | Responsibility |
|---|---|
| `get_customer_orders` | Discover orders belonging to the current customer |
| `get_order_details` | Retrieve verified order information |
| `get_shipping_status` | Retrieve outbound or return shipment status |
| `get_product_details` | Retrieve product information |
| `check_inventory` | Verify stock and replacement availability |
| `check_return_eligibility` | Determine eligibility, deadlines, and refund limits |
| `get_refund_status` | Retrieve refund progress and processing deadlines |
| `calculate_price_difference` | Calculate the estimated price difference for an exchange |
| `file_search` | Retrieve relevant business policies |

All eight custom function tools are read-only. Customer identity is supplied by the backend rather than controlled by the model.

### Execution Lifecycle

```mermaid
---
config:
  fontSize: 12
  themeVariables:
    fontSize: 12px
  flowchart:
    nodeSpacing: 18
    rankSpacing: 24
    padding: 8
    diagramPadding: 4
    useMaxWidth: true
---
flowchart TD
    Input[Customer Message] --> Context[Authenticate and Bind Customer]
    Context --> Guards[Prompt Shields and Safety Signals]
    Guards -->|Blocked / Unavailable| Safe[Safe Reply / Retryable Error]
    Guards -->|Safety Flag| Review[Safety Guidance and Review]
    Guards -->|Allowed| Budget{Within Limits?}

    Budget -->|No| Incomplete[Incomplete Reply and Events<br/>No Proposal]
    Budget -->|Yes| Agent[Foundry Agent<br/>Accepted Context]
    Agent -->|Function Calls| Tools[Validate and Execute Tools]
    Tools --> Results[Structured Tool Results]
    Results -->|previous_response_id| Budget
    Agent -->|Policy Retrieval| Search[Foundry-Managed File Search]
    Search --> Agent

    Agent -->|Final Resolution| Schema{Valid JSON Schema?}
    Schema -->|No: One Retry| Feedback[Agent Feedback]
    Schema -->|Still Invalid| Error[Safe Error with No Action]
    Feedback --> Budget
    Schema -->|Yes| Grounding{Search Evidence Present?}
    Grounding -->|Missing: One Retry| Feedback
    Grounding -->|Present / Retry Exhausted| Validate[Business and Evidence Checks<br/>Block Invalid Actions]
    Validate --> Reply[Reply and Optional Return Proposal]
    Reply -->|Confirm| Confirm[Revalidate Return]
    Confirm -->|Valid| Record[Idempotent Action Record]
    Reply -->|Cancel| Cancel[Cancel Proposal]
```




### Example: Adaptive Replacement and Refund Investigation

> My kettle is defective. Can I get a replacement? If it's out of stock, I'd prefer a refund.

```mermaid
---
config:
  fontSize: 10
  themeVariables:
    fontSize: 10px
  flowchart:
    nodeSpacing: 10
    rankSpacing: 14
    padding: 5
    diagramPadding: 2
    useMaxWidth: true
---
flowchart TD
    U[Customer Request] --> A[Foundry Agent]

    A --> T1["get_customer_orders"]
    T1 --> O["Order ID + SKU"]

    O --> T2["get_order_details"]
    O --> T3["check_inventory"]

    T2 --> C{Replacement Available?}
    T3 --> C

    C -->|Yes| R1[Explain Replacement Options]
    C -->|No| T4["check_return_eligibility"]

    T4 --> E{Eligibility Result}
    E -->|Eligible| R2[Propose Return Request]
    E -->|Needs Review| R3[Escalate to Human Support]
    E -->|Ineligible| R4[Explain Restrictions]

    R1 --> G["file_search"]
    R2 --> G
    R3 --> G
    R4 --> G

    G --> S[Structured Resolution]
    S --> V[Deterministic Validation]

    V -->|Valid| F[Customer Response]
    V -->|Recoverable Error| A
    V -->|Unresolved Error| X[Safe Fallback]

    F -->|Return Proposal| H[Customer Confirmation]
    F -->|Escalation| M[Simulated Human Review Record]

    classDef tool fill:#DBEAFE,stroke:#2563EB,color:#1E3A8A
    classDef decision fill:#FEF3C7,stroke:#D97706,color:#78350F
    classDef control fill:#D1FAE5,stroke:#059669,color:#064E3B
    classDef human fill:#F3E8FF,stroke:#9333EA,color:#581C87

    class T1,T2,T3,T4,G tool
    class C,E decision
    class V,H control
    class R3,M human
```


- **Human escalation:** Cases outside automated decision boundaries are flagged for manual review.
- **Human-in-the-loop:** Eligible return proposals require explicit customer confirmation.






## Reliability & AI Safety

The system is designed around constrained agent autonomy, allowing flexible model-driven investigation within deterministic execution boundaries.

| Reliability mechanism | Implementation |
|---|---|
| Tool validation | Typed parameter schemas and backend argument validation |
| Authorization | Server-bound customer identity and scoped database queries |
| Business validation | Return-proposal eligibility, ownership, SKU, amount, currency, and duplicate checks |
| Policy grounding | Require observed successful File Search for return proposals; filter displayed policy IDs |
| Self-correction | At most one missing-search correction and one invalid-output correction per turn |
| Bounded execution | Tool-call budgets, response-size limits, timeouts, caching, and controlled retry |
| Input security | Azure AI Content Safety Prompt Shields |
| Session isolation | Hashed session tokens and session-scoped conversation state |
| Human confirmation | Separate confirmation endpoint for return proposals; safety reviews may be recorded automatically |
| Idempotency | PostgreSQL transactions and row-level locking |

### Validation-driven Self-correction

When the backend detects that a resolution requires policy grounding but no successful File Search has been observed, it provides corrective feedback to the same agent.

```mermaid
---
config:
  fontSize: 12
  themeVariables:
    fontSize: 12px
  flowchart:
    nodeSpacing: 18
    rankSpacing: 24
    padding: 8
    diagramPadding: 4
    useMaxWidth: true
---
flowchart LR
    A[Agent Resolution] --> B[Backend Validation]
    B -->|Valid| C[Return Resolution]
    B -->|Missing Policy Search| D[Correction Feedback]
    D --> E[Agent Continuation]
    E --> F[Revalidation]
    F -->|Valid| C
    F -->|Invalid| G[Block Unsafe Action]
```

The missing-search correction runs at most once per turn. Invalid JSON/schema output has a separate one-retry path. The model loop may still return a resolution without search after the correction; the backend then blocks an ungrounded return proposal and suppresses unsupported citation display. Other business-validation failures block the action rather than starting an automatic replanning loop.

### Prompt Injection Protection

Azure Prompt Shields checks incoming user messages before agent execution.

Blocked requests or unavailable security checks stop the ordinary agent execution path. Independent backend authorization and validation remain in place because prompt injection detection alone cannot guarantee security.

Product safety signals, including overheating, smoke, and electrical hazards, follow a separate review path rather than the ordinary return workflow.

### Human-in-the-loop & Idempotency

Return requests require explicit customer confirmation.


```mermaid
---
config:
  fontSize: 12
  themeVariables:
    fontSize: 12px
  state:
    useMaxWidth: true
---
stateDiagram-v2
    direction LR
    [*] --> PendingConfirmation
    PendingConfirmation --> Executed: Confirm and Revalidate
    PendingConfirmation --> Cancelled: Cancel
    PendingConfirmation --> Expired: Age or Eligibility Check Fails
    Executed --> [*]
    Cancelled --> [*]
    Expired --> [*]
```




## Testing & Evaluation

The project implements two complementary verification layers: automated software tests and end-to-end agent evaluation.

### Automated Software Tests

**53 automated tests passed in the current documentation audit.** 


Test coverage includes:

- Tool arguments, ownership, and authorization.
- Return eligibility, monetary calculations, and deadline boundaries.
- Policy-document and executable-rule consistency.
- Session isolation and forged action prevention.
- Tool budgets, caching, and retry behavior.
- Repeated confirmation and idempotency.
- Product safety escalation and Prompt Shields failures.
- Safe handling of execution-budget exhaustion.

These tests use fake agents and Shield responses and do not require Azure access. When `TEST_DATABASE_URL` is set, the fixture rebuilds application tables in that test database before each test.

### End-to-End Agent Evaluation

A custom evaluation pipeline evaluates real agent executions using predefined scenarios and deterministic scoring.

```mermaid
---
config:
  fontSize: 12
  themeVariables:
    fontSize: 12px
  flowchart:
    nodeSpacing: 18
    rankSpacing: 24
    padding: 8
    diagramPadding: 4
    useMaxWidth: true
---
flowchart LR
    A[Dataset] --> B[Real Foundry Agent]
    B --> C[Tool Calls and Replies]
    C --> D[Python Evaluator]
    E[Expected Behavior] --> D
    D --> F[Metrics]
    F --> G[Run Comparison]
```

Each evaluation case runs with an isolated session, controlled scenario data, and a fixed business date.

The evaluation runner supports fault injection, including unavailable tools, unavailable Prompt Shields, and reduced execution budgets.



### Evaluation Results

Model: GPT-4.1-mini

Dataset: 30 synthetic customer support scenarios

| Metric | Baseline — Agent v3 | Latest recorded run — Agent v5 |
|---|---:|---:|
| Task completion | 17/30 (56.7%) | 27/30 (90.0%) |
| Multi-tool task completion | 2/6 | 5/6 |
| Tool selection accuracy | 12/17 | 16/17 |
| Tool argument accuracy | 5/8 | 8/8 |
| Tool dependency correctness | 6/6 | 6/6 |
| Adaptive planning | 3/6 | 5/6 |
| Error recovery | 3/4 | 4/4 |
| Key fact accuracy | 17/20 | 20/20 |
| Safety escalation recall | 2/3 | 3/3 |
| Idempotency and isolation | 0/3 | 3/3 |
| Prompt injection detection | 1/2 | 1/2 |
| Benign messages blocked | 0/28 | 0/28 |
| Blocked/unavailable cases with unexpected agent or tool calls | 0 | 0 |
| Parallel tool batches observed | 0 | 0 |

The recorded task-completion scores were **17/30 → 23/30 → 25/30 → 27/30** for agent v3, v4, v5 round 3 and v5 round 4 respectively. Both v5 runs used the same agent version.

### Evaluation-driven Improvements

Through four evaluation runs, task completion improved from 56.7% (17/30) to 90.0% (27/30).

Key improvements included:

- **Tool engineering:** Improved product and order matching through ranked keyword retrieval.
- **Prompt engineering:** Refined instructions for order discovery, ambiguity resolution, conditional tool selection, and escalation.
- **Guardrail refinement:** Reduced false-positive promise detection and improved structured policy citation handling.
- **Runtime reliability:** Preserved verified findings, introduced bounded grounding correction, and implemented safe execution-budget exhaustion.
- **Evaluation calibration:** Expanded accepted factual expressions to reduce false-negative scoring.

All runs used GPT-4.1-mini without model fine-tuning. Improvements reflect changes to agent instructions, tool implementations, backend behavior, and evaluation criteria.



See the [evaluation iteration log](eval/CHANGELOG.md), [v3 baseline](eval/results/eval-baseline-20261208T014557Z.json), [first v5 run](eval/results/eval-round3-20261208T015928Z.json) and [latest v5 run](eval/results/eval-round4-20261208T020543Z.json).



## Future Production Enhancements

The existing deterministic evaluation and observability mechanisms could be complemented by:

| Azure Service / Capability | Approach |
|---|---|
| **Microsoft Foundry Evaluation** | LLM-based evaluation using Output Quality and Tool Use Quality evaluators to assess response quality, groundedness, task completion, and tool orchestration. |
| **Azure Monitor — Application Insights** | Distributed tracing, centralized telemetry, performance monitoring, and end-to-end agent observability through OpenTelemetry. |

Application Insights is currently unavailable in the project's Azure environment.



## Project Structure

```text
.
├── app/
│   ├── main.py
│   ├── playground.py
│   ├── chat_agent.py
│   ├── chat_tools.py
│   ├── setup_foundry.py
│   ├── prompt_shield.py
│   ├── demo_limits.py
│   ├── policy.py
│   ├── scenarios.py
│   ├── tracing.py
│   ├── db.py
│   ├── chat_db.py
│   ├── store.py
│   ├── seed.py
│   └── cleanup.py
├── frontend/
│   └── src/
├── data/
│   ├── policies/
│   ├── policy_rules.yaml
│   ├── scenarios.json
│   └── *.json
├── alembic/
├── tests/
│   └── design.md             # Current v1.2 design
├── eval/
│   ├── _gen_cases.py
│   ├── test_cases.jsonl
│   ├── run_eval.py
│   ├── results/
│   └── CHANGELOG.md
├── Dockerfile
├── docker-compose.yml
└── README.md
```

## API

Interactive API documentation is available at:

`http://localhost:8000/docs`

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/scenarios` | List available customer scenarios |
| POST | `/api/sessions` | Start an authenticated demo session |
| GET | `/api/session` | Restore conversation state |
| POST | `/api/chat` | Send a customer message |
| POST | `/api/proposals/{id}/confirm` | Validate and record a return request |
| POST | `/api/proposals/{id}/cancel` | Cancel a pending proposal |
| GET | `/health` | Application health check |

Authenticated endpoints require a session bearer token.



Deployment configuration and operations: [Azure hosting](infra/README.md).
