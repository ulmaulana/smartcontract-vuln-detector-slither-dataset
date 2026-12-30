# Smart Contract Vulnerability Detector

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Node.js](https://img.shields.io/badge/Node.js-24-339933?logo=nodedotjs&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.121-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-required-4169E1?logo=postgresql&logoColor=white)
![XGBoost](https://img.shields.io/badge/XGBoost-3.0.5-EB5E28)

A web application that detects vulnerabilities in Ethereum smart contracts (Solidity) using a trained **TF-IDF + XGBoost** model. Each detection can be extended with **RAG-based explanations and mitigations** powered by ChromaDB, multilingual E5 embeddings, and DeepSeek V4.1 Flash.

---

## Table of Contents

- [Features](#features)
- [Vulnerability Categories](#vulnerability-categories)
- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
- [Usage](#usage)
- [Admin Commands](#admin-commands)
- [Development and Testing](#development-and-testing)
- [Deployment](#deployment)
- [Model Limitations](#model-limitations)

---

## Features

- **Multi-label detection**: scores each contract across eight vulnerability categories, with prediction scores and thresholds taken directly from the training artifacts.
- **RAG explanations and mitigations**: builds explanations from classifier findings, code excerpts, and retrieved references. Every displayed reference comes from a document that was actually retrieved.
- **Asynchronous analysis queue**: requests are processed by a Python worker through a PostgreSQL queue (`FOR UPDATE SKIP LOCKED`) with leasing, heartbeats, and bounded retries.
- **Accounts and history**: session-based authentication (Argon2id, HttpOnly cookies) and per-user history with search, filters, and re-analysis.
- **Comparison and evaluation**: compares results against an imported Ethical Hacking baseline on the same test contracts, and reports detection metrics, RAG grading, and user acceptance testing.
- **Result provenance**: every result records the model hash, bundle schema version, per-category thresholds, and source code hash.

## Vulnerability Categories

Labels, order, and thresholds are read directly from the model bundle's `manifest.json`.

| # | Label | Description |
|---|---|---|
| 1 | `access_control` | Missing or weak access control |
| 2 | `arithmetic` | Integer overflow / underflow |
| 3 | `other` | Other vulnerability patterns outside the main categories |
| 4 | `reentrancy` | External re-entry before state is updated |
| 5 | `unchecked_calls` | Unchecked return values of low-level calls |
| 6 | `locked_ether` | Ether that is locked and cannot be withdrawn |
| 7 | `bad_randomness` | Predictable sources of randomness |
| 8 | `double_spending` | Potential double spending |

## Architecture

```mermaid
flowchart LR
    U[Browser] --> W[Next.js<br/>UI + BFF]
    W -->|Route Handlers| A[FastAPI]
    A --> P[(PostgreSQL<br/>accounts, queue, history)]
    K[Python Worker] --> P
    K --> M[TF-IDF + XGBoost bundle]
    K --> C[(ChromaDB)]
    K --> D[DeepSeek API]
```

1. The user submits `.sol` code through the UI. Next.js forwards it to FastAPI through a same-origin BFF.
2. FastAPI stores the analysis and its queue job in a single transaction, then responds with `HTTP 202`.
3. The worker claims the job, runs CPU inference, and stores all eight predictions with their provenance.
4. On request, the worker retrieves references from ChromaDB and calls DeepSeek for explanations and mitigations. A failure at this stage never removes the detection results.

## Tech Stack

| Layer | Technologies |
|---|---|
| Frontend | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS 4, CodeMirror, Lucide |
| Backend | FastAPI, SQLAlchemy 2, Alembic, psycopg 3, Argon2 |
| Model | TF-IDF (10,000 features) + XGBoost, scikit-learn, SciPy |
| RAG | ChromaDB, sentence-transformers (`intfloat/multilingual-e5-small`), DeepSeek |
| Database | PostgreSQL |
| Deployment | Netlify (frontend), separate Python hosting (API and worker) |

## Project Structure

```text
.
├── apps/
│   ├── api/                  # FastAPI, worker, Alembic migrations, pytest suite
│   └── web/                  # Next.js App Router (UI + BFF)
├── scripts/local.mjs         # `pnpm dev` orchestrator
├── .env.example
└── netlify.toml
```

## Getting Started

### Prerequisites

| Requirement | Version |
|---|---|
| Node.js | 24 |
| pnpm | 11.25 |
| Python | 3.13 (matches the model bundle's export runtime) |
| PostgreSQL | Local or managed instance |

Install pnpm if it is not available yet:

```sh
npm install -g pnpm@11.25.0
```

On Windows, the [PostgreSQL installer](https://www.postgresql.org/download/windows/) includes SQL Shell and pgAdmin.

### 1. Set up the database

Open SQL Shell (`psql`) as the PostgreSQL administrator (usually `postgres`) and run:

```sql
CREATE ROLE capstone LOGIN;
\password capstone
CREATE DATABASE capstone OWNER capstone;
```

### 2. Configure the environment

`.env` is created automatically from `.env.example` the first time you run `pnpm dev`. At minimum, set the following:

| Variable | Description |
|---|---|
| `POSTGRES_PASSWORD` | Password for the `capstone` role |
| `POSTGRES_USER`, `POSTGRES_DB`, `POSTGRES_HOST`, `POSTGRES_PORT` | Adjust if they differ from the defaults |
| `DATABASE_URL` | Optional, for a managed PostgreSQL instance |
| `DEEPSEEK_API_KEY` | Optional, enables explanations and mitigations ([DeepSeek Platform](https://platform.deepseek.com/)) |

See [`.env.example`](.env.example) for the full list of variables and their defaults.

### 3. Run the application

From the project root:

```sh
pnpm dev
```

Wait for the **Aplikasi siap** ("App ready") message, then open [http://localhost:3000](http://localhost:3000).

This command automatically:

- installs any missing Node.js and Python dependencies,
- applies pending database migrations,
- starts FastAPI, the worker, and Next.js (with hot reload),
- starts ChromaDB when `DEEPSEEK_API_KEY` is set.

> [!NOTE]
> The first install may take several minutes. Python dependencies are only reinstalled when the requirements files change or a DeepSeek key is newly added.

**Operational notes**

- Web changes apply immediately. Python changes apply after restarting `pnpm dev`.
- Run only one `pnpm dev` instance. If a port is still in use, the command stops and reports the conflicting port.
- Ports can be changed through `APP_ORIGIN` (web), `INTERNAL_API_URL` (API), and `CHROMA_PORT` (ChromaDB).
- The local ChromaDB index is stored in `data/chroma` and the embedding model cache in `data/huggingface`.
- Outside `APP_ENV=production`, `localhost`, `127.0.0.1`, and `[::1]` on the same port are treated as equivalent. Other origins, such as LAN IP addresses, are rejected.

## Usage

The UI is in Indonesian. Page names are shown below with their English meaning.

| Page | Purpose |
|---|---|
| **Masuk** (Sign in) | Tick **Ingat saya di perangkat ini** (Remember me on this device) to stay signed in. The session lasts `REMEMBER_SESSION_TTL_SECONDS` (30 days by default) and is extended, at most once a day, whenever the app is opened. Without it, the session cookie is cleared when the browser closes. Signing out or changing the password still ends the session. |
| **Analisis** (Analysis) | Upload a `.sol` file or paste code. Results show the score and threshold for each category. In the findings panel, click **Buat penjelasan & mitigasi** (Generate explanation & mitigation) to start RAG; progress is shown live. |
| **Riwayat** (History) | Lists saved results for the signed-in account, filterable by file name, status, detected category, and date range. Re-analysis creates a new result linked to the original. |
| **Perbandingan** (Comparison) | Compares this system with the Ethical Hacking baseline on the same test contracts. |
| **Evaluasi** (Evaluation) | Shows detection metrics, RAG grading, and user acceptance testing results. |
| **Akun** (Account) | Shows the profile and lets the user change their password. |

The comparison and evaluation pages only show data after a common-test report has been imported. Ethical Hacking baseline outputs and shared test contracts are supplied separately.

> [!TIP]
> The first explanation request after startup takes longer because the embedding model has to load.

## Admin Commands

Register an account through the web app first, then run the following from `apps/api`:

<details open>
<summary><b>Windows (PowerShell)</b></summary>

```powershell
cd apps/api
..\..\.venv\Scripts\python.exe -m capstone_api.cli grant-researcher name@example.com
..\..\.venv\Scripts\python.exe -m capstone_api.cli index-knowledge
```

</details>

<details>
<summary><b>macOS / Linux</b></summary>

```sh
cd apps/api
../../.venv/bin/python -m capstone_api.cli grant-researcher name@example.com
../../.venv/bin/python -m capstone_api.cli index-knowledge
```

</details>

| Command | Purpose |
|---|---|
| `grant-researcher <email>` | Grants the researcher/admin role to an account |
| `index-knowledge` | Builds the RAG reference index in ChromaDB (ChromaDB must be running). Also runs automatically on the first explanation request. |
## Development and Testing

`pnpm dev` already runs every service. To debug the API or worker separately, stop `pnpm dev`, then run the following from `apps/api` using the `.venv` interpreter (each in its own terminal):

```sh
python -m alembic upgrade head
python -m uvicorn capstone_api.main:app --port 8000 --no-access-log
python -m capstone_api.worker
```

| Command | Purpose |
|---|---|
| `pnpm check` | TypeScript type checking |
| `pnpm build` | Builds the Next.js frontend |
| `python -m pytest` | Backend tests (from `apps/api`, requires `pytest==8.4.2`) |

For PostgreSQL-backed tests, use a separate, migrated test database and set `APP_ENV=test` and `CAPSTONE_TEST_POSTGRES=1`.

## Deployment

| Component | Target | Key configuration |
|---|---|---|
| Frontend (Next.js) | Netlify (`netlify.toml`) | `INTERNAL_API_URL`, `APP_ORIGIN`, `COOKIE_SECURE=true`, `APP_ENV=production`, `API_SERVICE_TOKEN`, `TRUSTED_CLIENT_IP_HEADER` |
| API and worker | Python hosting | Access to PostgreSQL and ChromaDB, the same `API_SERVICE_TOKEN`, `DEEPSEEK_API_KEY` |
| PostgreSQL and ChromaDB | Persistent storage | Must not depend on ephemeral filesystems |

- `API_SERVICE_TOKEN` must be at least 32 characters and identical on the frontend and the API.
- `TRUSTED_CLIENT_IP_HEADER` is required on the frontend in production. Use `x-nf-client-connection-ip` on Netlify. Elsewhere, name a header that your reverse proxy always overwrites. Without it, every API route returns 503, because login limits cannot tell visitors apart.
- AI provider keys live only in the Python environment.
- Use HTTPS between services whenever traffic leaves a private network.

## Model Limitations

- The model works **at the contract level**. It does not identify vulnerable lines, severity, an overall security score, or automatic patches.
- A negative result means the category score **did not reach its threshold**. It is not a guarantee that the contract is safe.
- Prediction scores are not accuracy.
- The bundle runs on CPU and is never retrained by the application. Vocabulary, IDF weights, and thresholds come from the exported training artifacts.
