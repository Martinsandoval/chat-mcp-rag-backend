# ai-service

AI backend powering the Aura chat assistant. Provides document ingestion, RAG-based Q&A, tool-calling (Gmail, Google Drive, printing), and a REST API consumed by the Next.js frontend.

---

## Requirements

- Python 3.12
- A Google Cloud OAuth 2.0 client (`credentials.json`) — needed for Gmail / Google Drive integrations
- An [Anthropic API key](https://console.anthropic.com/) — needed for the real agent (mock mode works without it)

---

## Local setup

### 1. Clone and enter the directory

```bash
git clone <repo-url>
cd ai-service
```

### 2. Create and activate a virtual environment

```bash
python3.12 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Create the `.env` file

```bash
cp .env.example .env   # or create it manually
```

Minimum contents:

```env
ANTHROPIC_API_KEY=sk-ant-...

# Set to true to skip Anthropic API calls (useful for UI testing without credits)
MOCK_AGENT=false

# Required for Google OAuth to work over plain HTTP in local dev
OAUTHLIB_INSECURE_TRANSPORT=1
OAUTHLIB_RELAX_TOKEN_SCOPE=1

# URL of the Next.js frontend (used for OAuth redirects)
FRONTEND_URL=http://localhost:3000
```

### 5. (Optional) Add Google OAuth credentials

Download your OAuth 2.0 Client ID JSON from [Google Cloud Console](https://console.cloud.google.com/) → APIs & Services → Credentials and place it at the project root:

```
ai-service/credentials.json
```

Make sure the following redirect URIs are registered in the Cloud Console:

```
http://127.0.0.1:5000/auth/gmail/callback
http://127.0.0.1:5000/auth/google-drive/callback
```

### 6. Run the server

```bash
flask run --port 5000
```

The API will be available at `http://127.0.0.1:5000`.

The SQLite database and vector store are created automatically on first run inside `instance/` and `db/`.

---

## Environment variables

| Variable | Required | Description |
|---|---|---|
| `ANTHROPIC_API_KEY` | Yes (unless `MOCK_AGENT=true`) | Anthropic API key |
| `MOCK_AGENT` | No | Set `true` to bypass the LLM entirely for testing |
| `OAUTHLIB_INSECURE_TRANSPORT` | Local dev | Allows OAuth over HTTP |
| `OAUTHLIB_RELAX_TOKEN_SCOPE` | Local dev | Allows Google to return extra scopes |
| `FRONTEND_URL` | No | Frontend origin for OAuth redirects (default: `http://localhost:3000`) |
| `DATABASE_URL` | No | SQLAlchemy DB URI (default: SQLite at `instance/ai_service.db`) |
| `SECRET_KEY` | Production | Flask session secret (default: insecure dev value) |

---

## REST API

### Chat

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/chat` | Send a message; start or continue a conversation |
| `GET` | `/conversations` | List all conversations |
| `GET` | `/conversations/<id>` | Get a conversation with its messages |

### Documents

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/upload` | Upload one or more files for RAG indexing |
| `GET` | `/upload/status` | List all uploaded files and their processing status |
| `DELETE` | `/upload/<id>` | Remove an uploaded file |

### Google Drive

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/drive/folders` | List Drive folders |
| `GET` | `/drive/folders/<id>/files` | List supported files in a folder |
| `POST` | `/drive/folders/<id>/process` | Download and parse files, store as datasets |
| `GET` | `/drive/datasets` | List processed datasets |
| `GET` | `/drive/datasets/<id>` | Get dataset rows (chart-ready JSON) |
| `DELETE` | `/drive/datasets/<id>` | Delete a dataset |
| `GET` | `/drive/folders/<id>/stream-logs` | SSE stream — parse `.log` files in real time |

### Auth

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/auth/gmail` | Start Gmail OAuth flow |
| `DELETE` | `/auth/gmail` | Disconnect Gmail |
| `GET` | `/auth/google-drive` | Start Google Drive OAuth flow |
| `DELETE` | `/auth/google-drive` | Disconnect Google Drive |
| `GET` | `/auth/status` | Check connection status for all integrations |

### Utilities

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/printers` | List available printers |
