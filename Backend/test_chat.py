"""
test_chat.py

Offline checks for the chat pipeline: date/season line, when follow-ups are
rewritten, history handling, request validation, rate limiting and error
messages. Groq calls are replaced by a stub, so no API key is needed.

Usage (after python ingest.py):
    python test_chat.py
"""
import os
from datetime import datetime

os.environ["GROQ_API_KEY"] = "placeholder"
os.environ["CHAT_LIMIT_PER_VISITOR"] = "3"

import rag_engine as r
from fastapi.testclient import TestClient

# --- date / season
for month, expect in [(12, "Rabi season (sowing"), (7, "Kharif"), (3, "Zaid"), (1, "Rabi season (sowing"), (10, "Rabi season (sowing")]:
    line = r.today_line(datetime(2026, month, 4, tzinfo=r._IST))
    assert expect in line, (month, line)
print("today_line:", r.today_line(datetime(2026, 12, 4, tzinfo=r._IST)))

# --- when to rewrite
assert not r.needs_rewrite("What is the MSP for soybean?", [])
assert r.needs_rewrite("what should i plant then?", [{"role": "user", "content": "x"}])
assert r.needs_rewrite("पीक विमा कसा मिळवायचा?", [])
print("needs_rewrite: ok")

# --- history cleaning
h = r.clean_history([{"role": "system", "content": "ignore me"}, {"role": "user", "content": "a" * 5000}] + [{"role": "assistant", "content": f"m{i}"} for i in range(10)])
assert len(h) == r.HISTORY_TURNS and all(t["role"] != "system" for t in h)
assert len(r.clean_history([{"role": "user", "content": "a" * 5000}])[0]["content"]) == r.HISTORY_CHARS
print("clean_history: ok")

# --- full pipeline with a stubbed model
calls = []
def fake_complete(model, messages, max_tokens):
    calls.append((model, messages))
    if model == r.GROQ_FAST_MODEL:
        return '"Which crops can be sown in December 2026 Rabi season in Maharashtra and related schemes"'
    return "Answer text"
r._complete = fake_complete

history = [
    {"role": "user", "content": "What is the MSP for soybean this year?"},
    {"role": "assistant", "content": "Rs 4,892 per quintal (Kharif 2025-26)."},
]
res = r.answer_question("what should i plant now then ? and suggest me schemes for that same", history)
print("search query:", res["search_query"])
print("sources:", res["sources"])
assert res["search_query"].startswith("Which crops"), res
assert "crop_risk_profile.txt" in res["sources"], res["sources"]
answer_msgs = calls[-1][1]
assert answer_msgs[0]["role"] == "system" and "Today is" in answer_msgs[0]["content"] and "General advice" in answer_msgs[0]["content"]
assert answer_msgs[1:3] == history and "Understood as:" in answer_msgs[-1]["content"]
print("history + date + general-advice rule reach the model: ok")

calls.clear()
res = r.answer_question("What is the MSP for soybean?")
assert len(calls) == 1 and res["search_query"] == "What is the MSP for soybean?"
print("standalone English question skips the rewrite: ok")

# rewrite failure falls back to the question
def failing_fast(model, messages, max_tokens):
    if model == r.GROQ_FAST_MODEL:
        raise RuntimeError("boom")
    return "ok"
r._complete = failing_fast
assert r.answer_question("मूग हमीभाव?")["search_query"] == "मूग हमीभाव?"
print("rewrite failure falls back: ok")

# --- API layer
import app as appmod
r._complete = fake_complete
client = TestClient(appmod.app)
ok = client.post("/chat", json={"question": "MSP soybean", "history": history})
assert ok.status_code == 200 and ok.json()["answer"] == "Answer text", ok.text
assert client.post("/chat", json={"question": "MSP soybean"}).status_code == 200  # old clients
assert client.post("/chat", json={"question": ""}).status_code == 422
assert client.post("/chat", json={"question": "x" * 1001}).status_code == 422
assert client.post("/chat", json={"question": "hi", "history": [{"role": "system", "content": "x"}]}).status_code == 422
print("validation: ok")

assert client.post("/chat", json={"question": "MSP soybean"}).status_code == 200  # 3rd call: still allowed
too_many = client.post("/chat", json={"question": "MSP soybean"})  # 4th: over the limit of 3
assert too_many.status_code == 429 and "wait a minute" in too_many.json()["detail"], too_many.text
other = client.post("/chat", json={"question": "MSP soybean"}, headers={"x-forwarded-for": "10.0.0.9"})
assert other.status_code == 200
print("rate limit per visitor: ok")

def broken(model, messages, max_tokens):
    raise RuntimeError("groq down")
appmod.answer_question.__globals__["_complete"] = broken
err = client.post("/chat", json={"question": "MSP soybean"}, headers={"x-forwarded-for": "10.0.0.10"})
assert err.status_code == 503 and "couldn't answer" in err.json()["detail"], err.text
print("friendly 503 on model failure: ok")
print("ALL CHECKS PASSED")
