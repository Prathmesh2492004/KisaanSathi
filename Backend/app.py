"""
app.py

FastAPI server that exposes a /chat endpoint for the frontend to call.
Run with: uvicorn app:app --reload
"""

import logging
import os
import threading
import time
from collections import defaultdict, deque
from typing import Literal

import openai
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from rag_engine import answer_question
from farmer_profile import FarmerProfile
from eligibility_engine import match_all_schemes

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("kisaansathi")

app = FastAPI(title="Kisaan Sahayak API")

# Frontend origins allowed to call this API. Set ALLOWED_ORIGINS to a
# comma-separated list in production, e.g. "https://kisaansathi.vercel.app".
ALLOWED_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in os.getenv("ALLOWED_ORIGINS", "http://localhost:5173").split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---- Rate limiting -----------------------------------------------------------
# /chat spends the free Groq quota, so limit how often it can be called:
# per visitor, and in total (Groq's free tier allows ~30 requests a minute per
# model, and each question uses two or three requests on the same model).

PER_VISITOR_PER_MINUTE = int(os.getenv("CHAT_LIMIT_PER_VISITOR", "8"))
TOTAL_PER_MINUTE = int(os.getenv("CHAT_LIMIT_TOTAL", "12"))

_calls = defaultdict(deque)   # visitor -> timestamps of recent /chat calls
_all_calls = deque()
_lock = threading.Lock()


def _visitor(request: Request):
    # Render and Vercel put the real client address first in X-Forwarded-For.
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")


def check_rate_limit(request: Request):
    now = time.monotonic()
    with _lock:
        for q in (_all_calls, _calls[_visitor(request)]):
            while q and now - q[0] > 60:
                q.popleft()
        if len(_calls[_visitor(request)]) >= PER_VISITOR_PER_MINUTE:
            raise HTTPException(429, "You're asking very quickly. Please wait a minute and try again.")
        if len(_all_calls) >= TOTAL_PER_MINUTE:
            raise HTTPException(429, "Sahayak is busy right now. Please try again in a minute.")
        _calls[_visitor(request)].append(now)
        _all_calls.append(now)
        # Forget visitors with no recent calls so the table doesn't grow forever.
        if len(_calls) > 1000:
            for key in [k for k, q in _calls.items() if not q]:
                del _calls[key]


# ---- Chat --------------------------------------------------------------------

class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    # Earlier messages in the conversation, oldest first. Optional, so older
    # clients that send only {"question": ...} keep working.
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)


class WebSource(BaseModel):
    title: str
    url: str


class ChatResponse(BaseModel):
    answer: str
    sources: list[str]
    # Government web pages used when the documents didn't have the answer.
    web_sources: list[WebSource] = []


@app.get("/")
def health_check():
    return {"status": "Kisaan RAG backend is running"}


@app.post("/chat", response_model=ChatResponse)
def chat(body: ChatRequest, request: Request):
    question = body.question.strip()
    if not question:
        raise HTTPException(422, "Please type a question.")
    check_rate_limit(request)

    try:
        result = answer_question(question, [t.model_dump() for t in body.history])
    except openai.RateLimitError:
        log.warning("Groq rate limit reached")
        raise HTTPException(503, "Sahayak is busy right now. Please try again in a minute.")
    except Exception:
        log.exception("Chat failed")
        raise HTTPException(503, "Sahayak couldn't answer just now. Please try again in a moment.")

    log.info(
        "chat: %r -> search %r -> %s, found in documents: %s, web: %s",
        question[:80], result["search_query"][:80], result["sources"],
        result.get("found_in_documents"), [s["url"] for s in result.get("web_sources", [])],
    )
    return ChatResponse(
        answer=result["answer"], sources=result["sources"], web_sources=result.get("web_sources", [])
    )


@app.post("/check-eligibility")
def check_eligibility(profile: FarmerProfile):
    results = match_all_schemes(profile)
    eligible_schemes = [r for r in results if r["eligible"]]
    return {
        "eligible_count": len(eligible_schemes),
        "total_schemes_checked": len(results),
        "results": results,
    }
