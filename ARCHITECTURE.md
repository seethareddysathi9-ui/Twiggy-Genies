 @'
# Twiggy Genie - System Architecture

## 1. Overview

Twiggy Genie is a conversational food-ordering application built around the Model Context Protocol (MCP).

The system consists of:

- A React frontend.
- A FastAPI commerce backend.
- A conversational agent.
- A remote MCP server.
- A PostgreSQL database hosted on Neon.

The conversational agent uses MCP tools to interact with commerce functionality instead of directly implementing each operation.

## 2. High-Level Architecture

```text
+-----------------------------+
|       React Frontend        |
|      Chat Interface         |
+--------------+--------------+
               |
               | HTTP Requests
               v
+-----------------------------+
|        FastAPI Backend      |
|                             |
| Authentication & Profiles  |
| Restaurant / Menu APIs      |
| Cart & Order APIs           |
| Agent Chat API              |
+--------------+--------------+
               |
               v
+-----------------------------+
|    Conversational Agent     |
|                             |
| Intent Understanding        |
| Conversation Context        |
| Preference Handling         |
| Clarification               |
+--------------+--------------+
               |
               | MCP Client
               v
+-----------------------------+
|       MCP Server            |
|                             |
| Eight Commerce Tools        |
| Authentication              |
| Input Validation            |
| Order Guardrails            |
+--------------+--------------+
               |
               | Shared Commerce Logic
               v
+-----------------------------+
|       PostgreSQL            |
|                             |
| Users and Profiles          |
| Restaurants and Dishes      |
| Carts and Orders            |
+-----------------------------+
```

The FastAPI application hosts both the REST API and MCP server. Commerce logic is shared where applicable to avoid inconsistent business rules.

## 3. Main Components

### 3.1 Frontend

The frontend provides the conversational interface.

Responsibilities:

- Accept natural-language requests.
- Display restaurant and menu information.
- Support cart and order interactions.
- Display conversational responses.

Technology: React and Vite.

Deployment: Vercel.

### 3.2 FastAPI Backend

The backend exposes REST API endpoints for application operations.

Responsibilities:

- User authentication.
- Profile management.
- Restaurant and menu access.
- Cart management.
- Order operations.
- Agent chat endpoint.
- Database interaction.

Deployment: Render.

### 3.3 Conversational Agent

The agent processes user messages and coordinates MCP tool calls.

Responsibilities:

- Identify user intent.
- Maintain conversational context.
- Ask clarification questions when needed.
- Apply available profile preferences.
- Coordinate restaurant discovery and ordering operations.

The current implementation uses deterministic conversational logic rather than an LLM-based tool-calling agent.

### 3.4 MCP Server

The MCP server exposes commerce functionality through Streamable HTTP.

Endpoint: `/mcp`

Available tools:

| Tool | Responsibility |
|---|---|
| search_restaurants | Search restaurants |
| get_menu | Retrieve restaurant menus |
| add_to_cart | Add dishes to cart |
| view_cart | View cart contents |
| preview_order | Preview an order |
| place_order | Place a confirmed order |
| track_order | Track an order |
| cancel_order | Cancel an order |

The server uses the MCP SDK and accepts authenticated requests from compatible MCP clients.

### 3.5 Database

PostgreSQL stores application data.

Main entities:

- Users
- User Profiles
- Restaurants
- Dishes
- Carts
- Cart Items
- Orders
- Order Items

SQLAlchemy manages database operations.

The database contains 120 restaurants and 3,000 dishes imported from the supplied dataset.

## 4. Request Flow

A typical restaurant discovery request follows this flow:

1. The user enters a message in the frontend.
2. The frontend sends the message to the agent API.
3. The backend validates authentication.
4. The agent interprets the request and available preferences.
5. The agent invokes the required MCP tool.
6. The MCP server validates and processes the operation.
7. The commerce logic accesses the database when required.
8. The MCP tool returns its result.
9. The agent generates a conversational response.
10. The frontend displays the response.

## 5. Authentication

Protected operations require user authentication.

The backend supports user signup and login. An authenticated user can access their own profile and commerce data.

For automated evaluation, the endpoint:

`POST /api/eval/token`

creates a fresh user profile and returns a token usable with the MCP server.

The MCP endpoint is:

`https://twiggy-genie-backend-oy81.onrender.com/mcp`

Authentication and cart isolation have been tested. Complete order-isolation behavior requires further verification.

## 6. Order Confirmation Flow

Order placement is separated into two stages.

### Stage 1: Preview

The `preview_order` tool:

- Reviews the current cart.
- Applies applicable business guardrails.
- Generates an order preview.
- Returns a confirmation ID.

### Stage 2: Confirmation

The `place_order` tool requires the confirmation ID returned by the preview stage.

The confirmation ID is handled by backend business logic rather than relying only on the agent's conversational instructions.

This separation is intended to prevent order placement without a valid preview and confirmation.

Expiration, repeated confirmation handling, and hidden edge cases require further verification.

## 7. Security and Safety

The application includes the following safeguards:

- Authentication for protected operations.
- User-specific cart and order ownership.
- Dietary preference filtering.
- Allergen-aware menu filtering.
- Order confirmation before placement.
- Additional approval for high-value orders.
- Restaurant and dish descriptions treated as untrusted data.

These safeguards are implemented in application logic where applicable. Implementation does not imply that every hidden safety scenario has been verified.

## 8. Evaluation

The project includes an M6 evaluation runner containing 25 conversational test cases.

The latest recorded run:

| Metric | Result |
|---|---:|
| Total requests | 25 |
| HTTP-level passed | 25 |
| HTTP-level failed | 0 |
| HTTP response check pass rate | 100% |
| Average latency | 16.906 seconds |

PASS means an HTTP 200 response with a non-empty reply.

The current runner does not fully measure:

- Semantic task success.
- Constraint violations.
- Tool-call counts.
- Model cost.

## 9. Current Limitations

- Deterministic conversational logic rather than an LLM-based agent.
- Saved dietary-profile enforcement is not fully verified in deployment.
- Multi-turn behavior requires further testing.
- Semantic evaluation is limited.
- Streaming responses and visible tool-call traces are not verified features.

## 10. Future Enhancements

- LLM-based tool calling.
- Streaming agent responses.
- Visible MCP tool execution traces.
- Improved live cart synchronization.
- More comprehensive semantic and safety evaluation.
- Production monitoring.

---

**Twiggy Genie - AI recommends. Humans approve.**
'@ | Set-Content -Path .\ARCHITECTURE.md -Encoding UTF8
``` id="4b14e2"

Then commit only this file:

```powershell
git add ARCHITECTURE.md
git commit -m "Clarify system architecture and limitations"
git push origin main
```

I made one important correction: your earlier diagram implied that every REST operation passes through the agent. The revised version distinguishes the agent flow from shared backend commerce logic.

After this, your two main documentation files will be updated. We can move to preparing your walkthrough without changing the working application.