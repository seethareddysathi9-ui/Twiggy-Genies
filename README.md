

@'

\# Twiggy Genie



\### Order food from any AI assistant using MCP



Twiggy Genie is an AI-powered conversational food ordering application. Users can discover restaurants, explore menus, manage carts, preview orders, and manage orders through natural-language conversations.



\## Problem Statement



Food ordering often requires users to navigate multiple screens and manually search, filter, and manage orders. Twiggy Genie simplifies this process through a conversational interface.



\## Key Features



\- User authentication and profile management

\- Restaurant discovery by city and preferences

\- Menu browsing and dish search

\- Cart management

\- Order preview and confirmation

\- Order tracking and cancellation

\- MCP integration with eight commerce tools

\- Dietary preference and allergen filtering

\- Budget-aware recommendations

\- Order confirmation and high-value order safeguards

\- Conversational context and clarification



\## Technology Stack



\### Backend

\- Python

\- FastAPI

\- SQLAlchemy

\- PostgreSQL

\- Model Context Protocol (MCP)

\- Pydantic



\### Frontend

\- React

\- TypeScript

\- Vite

\- Tailwind CSS



\## MCP Tools



1\. search\_restaurants

2\. get\_menu

3\. add\_to\_cart

4\. view\_cart

5\. preview\_order

6\. place\_order

7\. track\_order

8\. cancel\_order



\## Evaluation



The M6 evaluation runner tests 25 conversational requests.



Latest local evaluation:



| Metric | Result |

|---|---:|

| Total test cases | 25 |

| HTTP-level passed | 25 |

| HTTP-level failed | 0 |

| API response success rate | 100% |

| Average latency | 16.906 seconds |



Note: PASS means HTTP 200 with a non-empty reply. Semantic correctness and safety require additional manual review.



Run the evaluation from the backend directory:



```powershell

python eval\_runner.py

```



The runner generates evaluation\_results.json.



\## Project Structure



```text

twiggy-genie/

├── backend/

│   ├── app/

│   ├── requirements.txt

│   ├── eval\_runner.py

│   └── evaluation\_results.json

├── frontend/

├── dataset/

├── README.md

└── ARCHITECTURE.md

```



\## Running Locally



\### 1. Clone the repository



```bash

git clone <YOUR\_GITHUB\_REPOSITORY\_URL>

cd twiggy-genie

```



\### 2. Backend Setup



```powershell

cd backend

python -m venv venv

.\\venv\\Scripts\\Activate.ps1

python -m pip install -r requirements.txt

```



Configure environment variables using .env.example. Never commit your .env file or database credentials.



Start the backend:



```powershell

python -m uvicorn app.main:app --reload

```



API documentation: http://127.0.0.1:8000/docs



MCP endpoint: http://127.0.0.1:8000/mcp



\### 3. Frontend Setup



Follow the installation instructions in the frontend directory.



\## Safety and Reliability



\- Authentication is required for protected operations.

\- User data and carts are isolated by account.

\- Dietary and allergen preferences are considered during recommendations.

\- Order placement requires confirmation.

\- High-value orders require additional approval.

\- Restaurant and dish descriptions are treated as untrusted data.



\## Current Limitations



\- The conversational interface currently uses deterministic response logic.

\- Evaluation PASS status does not establish semantic correctness.

\- Tool-call metrics and model costs are not measured by the evaluation runner.

\- Production deployment and live service configuration must be verified separately.



\## Future Improvements



\- Streaming conversational responses

\- Visible MCP tool execution traces

\- Improved live cart synchronization

\- More comprehensive semantic and safety evaluation

\- Production deployment and monitoring



\## Author



Developed as an individual project for Accio Job AI Round 2.



\*\*Twiggy Genie - AI recommends. Humans approve.\*\*

'@ | Set-Content -Path .\\README.md -Encoding UTF8



