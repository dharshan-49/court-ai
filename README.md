# IL (Indian Law) AI — Indian Legal Assistant

A responsive Indian-law legal-information workspace with a static HTML/CSS/JavaScript frontend and a FastAPI + PostgreSQL backend. It includes account registration/login, case workspaces and timelines, a context-aware OpenAI consultation, evidence upload, case-update notifications, an editable-in-browser complaint preview, and PDF export.

IL (Indian Law) AI is an assistance tool, not a law firm or substitute for advice from a qualified Indian Advocate. AI-generated categories, authorities, provisions, and drafts are preliminary and must be checked before use.

## Requirements

- Python 3.11+
- Docker Desktop (or a PostgreSQL 14+ server)
- An OpenAI API key for AI consultations (account, case-management, uploads, and the frontend can otherwise be explored)
- A static file server for the frontend (for example, VS Code Live Server)

## Run locally

1. Start PostgreSQL: `docker compose up -d db`
2. Copy `backend/.env.example` to `backend/.env`. Set a unique `JWT_SECRET` (at least 32 characters), your `OPENAI_API_KEY`, and `DATABASE_URL` if needed.
3. In PowerShell, create and activate a virtual environment, then install and run the API:

   ```powershell
   cd backend
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   uvicorn app.main:app --reload
   ```

4. The workspace Live Server root is configured to `frontend/`; click **Go Live** to open the website directly at `http://localhost:5500`. If using another origin, add it to `FRONTEND_ORIGINS` and restart the API.
5. Open the frontend. The default API address is `http://localhost:8000/api`. To change it, set `window.NYAYAAI_API` before `app.js` in `frontend/index.html`.

The API health check is at `/api/health`; interactive API documentation is at `/docs`.

## Deploying to Vercel

The Vercel project must use the repository root as its Root Directory so it can build both the FastAPI app and the static frontend. The FastAPI entrypoint is configured in `pyproject.toml`; the frontend is served from `frontend/`.

Configure these Vercel environment variables for Production (and Preview if needed):

- `DATABASE_URL`: a reachable managed PostgreSQL URL; Vercel Functions cannot use the local Docker database.
- `JWT_SECRET`: a unique secret of at least 32 characters.
- `ENVIRONMENT=production`
- `COOKIE_SECURE=true`
- `FRONTEND_ORIGINS`: the exact deployed Vercel origin, such as `https://your-project.vercel.app`.
- `OPENAI_API_KEY` if AI consultations should be enabled.

The API uses `/api` on the same origin as the frontend in production. Verify `/api/health` returns `{"status":"ok"}` after deployment. Vercel's `/tmp` storage is temporary; uploaded documents are not durable and need persistent object storage before production use.

## Key behavior

- AI conversations are prompted to ask one relevant question at a time, avoid repeating answered questions, and use only Indian law. A completed report includes a recommended filing route, Indian legal references where facts support them, authority, document checklist, evidence gaps, complaint draft, next steps, and the requested disclaimer. OpenRouter keys (`sk-or-v1-...`) are routed automatically; the default model is mapped to `openai/gpt-4o-mini`. Other OpenAI-compatible providers can be configured with `OPENAI_BASE_URL` and `OPENAI_MODEL`.
- Complaints can be reviewed and printed from the consultation, or downloaded as a PDF from the case/draft workspace.
- Account sessions use a 12-hour HttpOnly cookie and Argon2-hashed passwords. Cookies use SameSite=Lax locally and SameSite=None with `COOKIE_SECURE=true` for a separately hosted HTTPS frontend/API.
- Uploads are limited to 15 MB and an allowlist of document/image/audio/video extensions. Files are stored under `UPLOAD_DIR`; do not expose that folder as a public static directory.
- The forgot-password screen is present, but password recovery is disabled until a verified email provider and secure, expiring reset tokens are configured; requests return an explicit service-unavailable message rather than pretending an email was sent.

## Before production

Use schema migrations rather than `create_all`, set secrets through a secret manager, enable HTTPS and secure cookies, configure rate limiting and audit/retention policies, add malware scanning and private object storage for uploads, and connect a verified email service for account recovery. Restrict CORS to the deployed frontend origin. Review the legal prompt, generated authority/jurisdiction, current Indian law, privacy obligations, and accessibility with qualified specialists before launch. The app does not promise a legal outcome and is not an emergency service.
