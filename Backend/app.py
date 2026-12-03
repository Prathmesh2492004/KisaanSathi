"""
app.py

FastAPI server that exposes a /chat endpoint for the frontend to call.
Run with: uvicorn app:app --reload
"""

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from rag_engine import answer_question
from farmer_profile import FarmerProfile
from eligibility_engine import match_all_schemes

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


class ChatRequest(BaseModel):
    question: str


class ChatResponse(BaseModel):
    answer: str
    sources: list[str]


@app.get("/")
def health_check():
    return {"status": "Kisaan RAG backend is running"}


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest):
    result = answer_question(request.question)
    return ChatResponse(answer=result["answer"], sources=result["sources"])


@app.post("/check-eligibility")
def check_eligibility(profile: FarmerProfile):
    results = match_all_schemes(profile)
    eligible_schemes = [r for r in results if r["eligible"]]
    return {
        "eligible_count": len(eligible_schemes),
        "total_schemes_checked": len(results),
        "results": results,
    }
