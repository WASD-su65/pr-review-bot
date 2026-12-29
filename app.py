import os
import secrets
import httpx2
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from google.genai import errors as genai_errors
from pydantic import BaseModel
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

from reviewer import ReviewError, summarize_diff
from typing import Optional

MAX_DIFF_CHARS = 100_000
REVIEWS = Counter("reviews_total", "Review requests by outcome", ["outcome"])
MODEL_SECONDS = Histogram("model_request_seconds", "Time spent waiting for the model")

app = FastAPI(title="pr-review-bot")

class ReviewRequest(BaseModel):
    diff: str

@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

@app.get("/health")
def health():
    return {"status": "ok"}

def require_api_key(x_api_key: Optional[str] = Header(default=None)):
    expected = os.environ.get("REVIEW_API_KEY")
    if not expected:
        raise HTTPException(status_code=500, detail="server API key is not configured")
    if x_api_key is None or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="invalid or missing API key")


@app.post("/review", dependencies=[Depends(require_api_key)])
def review(request: ReviewRequest):
    if not request.diff.strip():
        raise HTTPException(status_code=400, detail="diff is empty")
    if len(request.diff) > MAX_DIFF_CHARS:
        raise HTTPException(status_code=413, detail="diff is too large")
    try:
        with MODEL_SECONDS.time():
            result = summarize_diff(request.diff)
        REVIEWS.labels(outcome="ok").inc()
        return result
    except ReviewError as e:
        REVIEWS.labels(outcome="invalid_output").inc()
        raise HTTPException(status_code=502, detail=str(e))
    except genai_errors.APIError as e:
        REVIEWS.labels(outcome="model_error").inc()
        raise HTTPException(status_code=502, detail=f"model API error: {e}")
    except httpx2.TimeoutException:
        REVIEWS.labels(outcome="timeout").inc()
        raise HTTPException(status_code=504, detail="model API timed out")