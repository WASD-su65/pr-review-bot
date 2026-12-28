import os
import secrets
import httpx2
from fastapi import Depends, FastAPI, Header, HTTPException
from google.genai import errors as genai_errors
from pydantic import BaseModel

from reviewer import ReviewError, summarize_diff
from typing import Optional


MAX_DIFF_CHARS = 100_000

app = FastAPI(title="pr-review-bot")


class ReviewRequest(BaseModel):
    diff: str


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
        return summarize_diff(request.diff)
    except ReviewError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except genai_errors.APIError as e:
        raise HTTPException(status_code=502, detail=f"model API error: {e}")
    except httpx2.TimeoutException:
        raise HTTPException(status_code=504, detail="model API timed out")