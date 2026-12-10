import asyncio
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from .engine import NightWatch
from .errors import ApiError
from .validation import validate_event

app = FastAPI(title="The Innovators | Night Watch API", version="0.1.0")
engine = NightWatch()

@app.exception_handler(ApiError)
async def api_error_handler(_: Request, exc: ApiError):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.code})

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/decide")
async def decide(request: Request):
    try:
        event = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "MALFORMED_JSON"})
    validate_event(event)
    loop = asyncio.get_running_loop()
    status, body = await loop.run_in_executor(
        engine.executor, engine.decide, event
    )
    return JSONResponse(status_code=status, content=body)
