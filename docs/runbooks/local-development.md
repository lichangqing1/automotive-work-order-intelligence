# Local development runbook

## Container path

```bash
cp .env.example .env
docker compose up --build
```

The API is available at `http://localhost:8000/docs`. Liveness is public at
`/health/live`; readiness verifies PostgreSQL at `/health/ready` and requires a
configured bearer credential. Generate local-only credentials and configure
them as described in [API authentication](../API_AUTHENTICATION.md) before using
protected routes. Do not commit the resulting `.env` file.

## Native Python path

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
docker compose up -d postgres redis
alembic upgrade head
pytest -q
uvicorn automotive_quality.api.main:app --reload
```

## Streamlit AI Test Workbench

Start the API with `LLM_PROVIDER=mock` and `ISSUE_TRACKER=local` for a demo
without model calls or Jira access. Configure a local **operator** principal
using [API authentication](../API_AUTHENTICATION.md). The API receives its
token digest; the Streamlit process receives the matching raw token in
`API_BEARER_TOKEN`. A reader can view existing dashboard data but cannot
create requirements or invoke the Workbench AI actions.

From the repository root, with that token already in the process environment:

```bash
source .venv/bin/activate
export API_BASE_URL=http://127.0.0.1:8000
python -m streamlit run dashboard/app.py --server.address 127.0.0.1
```

Open `http://127.0.0.1:8501` and choose **AI Test Workbench**. Enter
`OTA validation` as Summary and `Resolved OTA work orders must contain
resolved_at.` as Description. Click **Create Requirement**, **Analyze
Requirement**, then **Generate Tests**. Check the requirement and AI run IDs,
candidate counts, test-case version IDs and `REVIEW_REQUIRED` review status.
**Refresh review status** reads the persisted review. The mock response is a
deterministic fixture. Optional acceptance criteria are saved with the
requirement and included as a separate field in persisted AI analysis and
generation unless they repeat the description.

## Database reset

For a disposable local environment only:

```bash
docker compose down -v
docker compose up -d postgres redis
alembic upgrade head
```
