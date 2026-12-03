"""
rag_engine.py

Core RAG logic: takes a farmer's question, retrieves the most relevant chunks
from the ChromaDB store built by ingest.py, and asks Groq to answer using only
that retrieved context.

Retrieval is hybrid: the top chunks by embedding similarity, plus the top
chunks by keyword (BM25) match. The embedding model is English-only, so it
misses Indian crop and scheme names such as "moong", "udid" or "karjmafi";
keyword search catches them. Measured with eval_retrieval.py.
"""

import math
import os
import re
from collections import Counter

from dotenv import load_dotenv
import chromadb
from chromadb.utils import embedding_functions
from openai import OpenAI

load_dotenv()

CHROMA_DB_DIR = os.path.join(os.path.dirname(__file__), "chroma_db")
COLLECTION_NAME = "kisaan_schemes"
VECTOR_K = 3   # chunks taken from embedding search
KEYWORD_K = 2  # further chunks taken from keyword search (skipping duplicates)

# Groq retires models over time (llama-3.3-70b-versatile was shut down in
# Aug 2026), so the model is configurable. See console.groq.com/docs/models.
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

_embedding_fn = embedding_functions.ONNXMiniLM_L6_V2()
_client = chromadb.PersistentClient(path=CHROMA_DB_DIR)
_collection = _client.get_collection(name=COLLECTION_NAME, embedding_function=_embedding_fn)

_groq_client = OpenAI(
    api_key=os.getenv("GROQ_API_KEY"),
    base_url="https://api.groq.com/openai/v1",
)

SYSTEM_PROMPT = """You are Kisaan Sahayak, a helpful assistant for Indian farmers.
Answer questions about government schemes, crop insurance, loans, and agricultural
support using ONLY the context provided below. If the context does not contain the
answer, say you don't have that information and suggest the farmer contact their
nearest Krishi Vigyan Kendra or the helpline number.

Each context block starts with the document and section it comes from, such as
"[Minimum Support Price (MSP) ... > KHARIF 2025 MSP]". If the farmer asks about
"this year" or a season and the context only has figures for another season,
give the latest figure you have, say which season or year it is for, and tell
them to confirm the current figure. Figures marked [VERIFY] may have changed:
give them, but say they should be confirmed with the office or helpline.

Keep answers simple, clear, and practical. Avoid jargon. Use short sentences."""


# ---- Keyword (BM25) index over the same chunks -------------------------------

_STOPWORDS = set(
    "a an the is are was what how much many do does i my me for of on in to and "
    "or be will can get any this that with from per under by at it as".split()
)


def _tokens(text):
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOPWORDS]


_all = _collection.get(include=["documents", "metadatas"])
_CHUNK_IDS = _all["ids"]
_CHUNKS = dict(zip(_CHUNK_IDS, zip(_all["documents"], _all["metadatas"])))
_CHUNK_TF = [Counter(_tokens(doc)) for doc in _all["documents"]]
_CHUNK_LEN = [sum(tf.values()) for tf in _CHUNK_TF]
_AVG_LEN = sum(_CHUNK_LEN) / max(len(_CHUNK_LEN), 1)
_DOC_FREQ = Counter(term for tf in _CHUNK_TF for term in tf)


def keyword_search(query, n, k1=1.5, b=0.75):
    """Chunk ids ranked by BM25 score for the query's words."""
    total = len(_CHUNK_IDS)
    scored = []
    for idx, tf in enumerate(_CHUNK_TF):
        score = 0.0
        for term in _tokens(query):
            if term in tf:
                idf = math.log(1 + (total - _DOC_FREQ[term] + 0.5) / (_DOC_FREQ[term] + 0.5))
                norm = tf[term] + k1 * (1 - b + b * _CHUNK_LEN[idx] / _AVG_LEN)
                score += idf * tf[term] * (k1 + 1) / norm
        if score > 0:
            scored.append((score, idx))
    scored.sort(reverse=True)
    return [_CHUNK_IDS[idx] for _, idx in scored[:n]]


def vector_search(query, n):
    """Chunk ids ranked by embedding similarity."""
    return _collection.query(query_texts=[query], n_results=n)["ids"][0]


def retrieve_ids(query, vector_k=VECTOR_K, keyword_k=KEYWORD_K):
    """Top `vector_k` chunks by embedding, then the best `keyword_k` keyword
    matches that aren't already included."""
    ids = vector_search(query, vector_k)
    for chunk_id in keyword_search(query, vector_k + keyword_k + 5):
        if len(ids) >= vector_k + keyword_k:
            break
        if chunk_id not in ids:
            ids.append(chunk_id)
    return ids


def retrieve_context(query):
    """Return the retrieved chunks formatted with their source filename, plus
    a list of unique source files used."""
    context_blocks = []
    sources = []
    for chunk_id in retrieve_ids(query):
        chunk, meta = _CHUNKS[chunk_id]
        context_blocks.append(f"[Source: {meta['source']}]\n{chunk}")
        if meta["source"] not in sources:
            sources.append(meta["source"])

    return "\n\n---\n\n".join(context_blocks), sources


def answer_question(query):
    """Full RAG pipeline: retrieve relevant chunks, then ask Groq to answer
    grounded in that context. Returns a dict with the answer text and sources."""
    context, sources = retrieve_context(query)

    user_message = f"""Context:
{context}

Farmer's question: {query}"""

    extra = {}
    if GROQ_MODEL.startswith("openai/gpt-oss"):
        # Reasoning model: keep reasoning short so it doesn't use up the
        # token budget meant for the answer.
        extra["reasoning_effort"] = "low"

    response = _groq_client.chat.completions.create(
        model=GROQ_MODEL,
        max_tokens=2048,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_message}
        ],
        **extra,
    )

    answer_text = response.choices[0].message.content

    return {"answer": answer_text, "sources": sources}
