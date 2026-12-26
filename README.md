 @'
# Twiggy Genie

### Order food from any AI assistant using MCP

Twiggy Genie is a conversational food-ordering application. Users can discover restaurants, explore menus, manage carts, preview orders, and manage orders through natural-language conversations.

## Problem Statement

Food ordering often requires users to navigate multiple screens and manually search, filter, and manage orders. Twiggy Genie simplifies this process through a conversational interface and a standardized MCP server.

## Live Project

- Frontend: https://twiggy-genies.vercel.app/
- Backend: https://twiggy-genie-backend-oy81.onrender.com/
- API documentation: https://twiggy-genie-backend-oy81.onrender.com/docs
- MCP endpoint: https://twiggy-genie-backend-oy81.onrender.com/mcp

## Key Features

- User authentication and profile management
- Restaurant discovery by city and preferences
- Menu browsing and dish search
- Cart management
- Order preview and confirmation
- Order tracking and cancellation
- MCP integration with eight commerce tools
- Dietary preference and allergen filtering
- Budget-aware recommendations
- Conversational context and clarification

## Technology Stack

### Backend

- Python
- FastAPI
- SQLAlchemy
- PostgreSQL (Neon)
- Model Context Protocol (MCP)
- Pydantic

### Frontend

- React
- Vite

## MCP Tools

1. `search_restaurants`
2. `get_menu`
3. `add_to_cart`
4. `view_cart`
5. `preview_order`
6. `place_order`
7. `track_order`
8. `cancel_order`

## Evaluation Token

Automated evaluators can create a fresh user profile through:

`POST /api/eval/token`

Example request:

```json
{
  "diet": "veg",
  "allergens": ["peanuts"],
  "city": "Hyderabad",
  "budget": 500
}
```

The endpoint returns a token in this format:

```json
{
  "token": "..."
}
```

Use the returned token as the Bearer token when connecting to the MCP endpoint. Each evaluation request creates a fresh user profile.

## Evaluation Results

The M6 evaluation runner executes 25 conversational requests.

| Metric | Result |
|---|---:|
| Total test cases | 25 |
| HTTP-level passed | 25 |
| HTTP-level failed | 0 |
| HTTP response check pass rate | 100% |
| Average latency | 16.906 seconds |

**Important:** PASS means HTTP 200 with a non-empty reply. These results do not establish 100% task success, semantic correctness, or safety.

Run the evaluation from the backend directory:

```powershell
python eval_runner.py
```

The runner generates `evaluation_results.json`.

## Project Structure

```text
twiggy-genie/
├── backend/
│   ├── app/
│   ├── requirements.txt
│   ├── eval_runner.py
│   └── evaluation_results.json
├── frontend/
├── dataset/
├── README.md
└── ARCHITECTURE.md
```

## Running Locally

### 1. Clone the repository

```bash
git clone https://github.com/seethareddysathi9-ui/Twiggy-Genies.git
cd Twiggy-Genies
```

### 2. Backend Setup

```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Configure environment variables using `.env.example`. Never commit your `.env` file or database credentials.

Start the backend:

```powershell
python -m uvicorn app.main:app --reload
```

- API documentation: http://127.0.0.1:8000/docs
- MCP endpoint: http://127.0.0.1:8000/mcp

### 3. Frontend Setup

```powershell
cd frontend
npm install
npm run dev
```

## Safety and Reliability

- Authentication is required for protected operations.
- User data and carts are designed to be isolated by account.
- Dietary and allergen preferences are considered during recommendations.
- Order placement requires confirmation.
- High-value orders require additional approval.
- Restaurant and dish descriptions are treated as untrusted data.

## Current Limitations

- The conversational interface currently uses deterministic response logic.
- Saved dietary-profile enforcement has not been fully verified in deployment.
- Evaluation PASS status does not establish semantic correctness.
- Tool-call metrics and model costs are not measured by the evaluation runner.
- Streaming responses and visible tool-call traces are not currently documented as verified features.

## Future Improvements

- Streaming conversational responses
- Visible MCP tool execution traces
- Improved live cart synchronization
- More comprehensive semantic and safety evaluation
- Production monitoring

## Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md) for system architecture and design details.

## Author

Developed as an individual project for Accio Job AI Round 2.

**Twiggy Genie — AI recommends. Humans approve.**
'@ | Set-Content -Path .\README.md -Encoding UTF8
```

Then run these three commands:

```powershell
git add README.md
git commit -m "Improve submission README"
git push origin main
```

Only the README will be changed. I based the documentation on your supplied content and previously verified deployment details; I haven't independently verified the current repository contents in this step.