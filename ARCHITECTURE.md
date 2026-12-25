# Twiggy Genie - System Architecture

## 1. Overview

Twiggy Genie is a conversational food ordering application built around the Model Context Protocol (MCP).

It connects a frontend chat interface to a FastAPI backend, a conversational agent, MCP commerce tools, and a PostgreSQL database.

## 2. High-Level Architecture

```text
+-----------------------------+
|       React Frontend        |
|     Chat User Interface     |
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
| Clarification                |
| Safety Checks               |
+--------------+--------------+
               |
               | MCP Client
               v
+-----------------------------+
|       MCP Server            |
|                             |
| search_restaurants          |
| get_menu                    |
| add_to_cart                 |
| view_cart                   |
| preview_order               |
| place_order                 |
| track_order                 |
| cancel_order                |
+--------------+--------------+
               |
               v
+-----------------------------+
|       PostgreSQL            |
|                             |
| Users                       |
| User Profiles               |
| Restaurants                 |
| Dishes                      |
| Carts                       |
| Cart Items                  |
| Orders                      |
| Order Items                 |
+-----------------------------+
```

## 3. Main Components

### 3.1 Frontend

The frontend provides the conversational interface through which users interact with Twiggy Genie.

Responsibilities:

- Accept natural-language requests.
- Display restaurant and menu information.
- Support cart and order interactions.
- Display conversational responses.

Technologies: React, TypeScript, Vite, and Tailwind CSS.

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

### 3.3 Conversational Agent

The agent processes user messages and coordinates MCP tool calls.

Responsibilities:

- Identify user intent.
- Maintain conversational context.
- Ask clarification questions when needed.
- Apply profile preferences.
- Coordinate restaurant discovery and ordering operations.

The current implementation uses deterministic conversational logic.

### 3.4 MCP Server

The MCP server exposes commerce functionality as tools that an MCP-compatible client can invoke.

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

SQLAlchemy is used for database operations.

## 4. Request Flow

A typical restaurant discovery request follows this flow:

1. The user enters a message in the frontend.
2. The frontend sends the message to the FastAPI agent endpoint.
3. The backend validates the user's authentication.
4. The backend retrieves the user's profile preferences.
5. The conversational agent interprets the request.
6. The agent invokes the required MCP tool.
7. The MCP server processes the operation.
8. The backend retrieves the result.
9. The agent generates a conversational response.
10. The frontend displays the response.

## 5. Security and Safety

Twiggy Genie incorporates the following safeguards:

- Authentication for protected API operations.
- User-specific cart and order isolation.
- Dietary preference filtering.
- Allergen-aware menu filtering.
- Order confirmation before placement.
- Additional approval for high-value orders.
- Protection against repeated confirmation use.
- Validation of order state before execution.
- Untrusted restaurant and dish descriptions are treated as data, not instructions.

## 6. Evaluation

The project includes an M6 evaluation runner containing 25 conversational test cases.

The latest run recorded:

- Total requests: 25
- HTTP-level passed: 25
- HTTP-level failed: 0
- API response success rate: 100%
- Average latency: 16.906 seconds

The evaluation runner measures HTTP response success and latency. Semantic correctness, safety violations, tool-call counts, and model cost require separate evaluation or instrumentation.

## 7. Future Enhancements

- Streaming agent responses.
- Visible MCP tool execution traces.
- Improved live cart synchronization.
- More extensive semantic evaluation.
- Production deployment and monitoring.
- Improved conversational experience.

---

**Twiggy Genie - AI recommends. Humans approve.**
