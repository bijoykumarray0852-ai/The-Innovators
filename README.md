# The Innovators — Night Watch API

FastAPI implementation workspace for Byte City / RUET CSE Fest 2K27 Mission 01.

## Run locally (Debian 13)

```bash
sudo apt update
sudo apt install -y python3 python3-venv
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Check `http://127.0.0.1:8000/health` and interactive docs at `http://127.0.0.1:8000/docs`.

## Tests

```bash
pytest -q
```

## Current implementation status

This is an **engineering scaffold, not a submission-ready solution**. Implemented: HTTP routes, basic envelope validation, session/account isolation, exact duplicate response replay, ACK for non-money events, basic incoming credits, baseline money-out pipeline checks for frozen accounts and insufficient funds, and starter tests.

Critical unfinished requirements: full English rule-language compiler, all official features/facts, out-of-order buffering and gap timeout semantics, complete hold capacity and analyst verdict lifecycle, full validation/error edge cases, and concurrency-safe persistent state. The current compiler intentionally returns `422 COMPILATION_FAILED` for non-empty rule lists instead of inventing interpretations. Do not deploy this version as a final contest solution.

## Official challenge contract notes

- `GET /health` → HTTP 200 `{"status":"ok"}`.
- `POST /decide` receives every event type.
- Valid non-money events return `ACK`.
- The grader expects exact HTTP status and response fields; `/decide` has an 8-second request timeout.
- Sessions are isolated; duplicate `seq` with identical payload must replay the original response.
- Money-in events are credited without rule evaluation; money-out events follow the ordered decision pipeline.

## AI tools used

ChatGPT was used as a coding assistant for initial scaffolding and test planning. Team members must review, understand, test, and disclose tools accurately in the final submission.

## Deploy to Render (prepared configuration)

This repository includes `render.yaml` for a Render Web Service. Push the project to a GitHub repository, then in Render choose **New → Blueprint** and connect that repository. Render will read `render.yaml` and configure the service. After deployment, verify:

- `GET https://YOUR-SERVICE.onrender.com/health` returns HTTP 200 and `{"status":"ok"}`.
- `POST https://YOUR-SERVICE.onrender.com/decide` is reachable.

Use the HTTPS base URL (without `/health`) in the contest form. Record the exact deployed Git commit with `git rev-parse HEAD`.

**Important:** Passing the local test suite does not establish full contest compliance. Review the official problem statement and run the complete Night 0 expected-response suite before submitting. Do not submit an API that has not been validated end-to-end.
