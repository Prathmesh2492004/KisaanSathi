# KisaanSathi

[![CI](https://github.com/Prathmesh2492004/KisaanSathi/actions/workflows/ci.yml/badge.svg)](https://github.com/Prathmesh2492004/KisaanSathi/actions/workflows/ci.yml)

**A farmer-first platform that tells you which government schemes you actually qualify for, not just what exists.**

Indian farmers can apply for dozens of central and Maharashtra state schemes, but finding out which ones apply to *them* means reading long official documents full of exclusions and conditions. KisaanSathi does two things:

1. **Checks eligibility** for 12 schemes from a short form, and explains *why* the farmer qualifies or doesn't, with the benefit and the documents to bring.
2. **Answers questions** in plain language ("How do I claim crop insurance after a drought?") in English, मराठी or हिंदी, using retrieval-augmented generation over 21 scheme and guidance documents, and shows the sources it used. When the documents don't have the answer (this year's MSP, the latest PM-KISAN instalment), it searches Indian government websites and links to them.

## Live demo

- **App:** https://kisaansathi-two.vercel.app
- **API:** https://kisaansathi-api.onrender.com (health check at `/`)

The API runs on Render's free plan, which sleeps after 15 minutes without traffic: the first question after a pause can take about a minute while it wakes up.

## Screenshots

**Eligibility results.** Each scheme shows its benefit and the documents to bring.

![Eligibility results: 6 of 12 schemes](docs/images/eligible.jpg)

| Every "not eligible" gives the exact reason | Ask Sahayak answering in Marathi |
|---|---|
| ![Not eligible, with reasons](docs/images/not-eligible.jpg) | ![Chat answer in Marathi](docs/images/ask.jpg) |

| Home page | A short 4-step form |
|---|---|
| ![Home page](docs/images/home.jpg) | ![Eligibility form](docs/images/form.jpg) |

## How it works

```mermaid
flowchart LR
    F[React + Vite frontend<br>Vercel] -->|POST /check-eligibility| E[Rule-based eligibility engine]
    F -->|POST /chat + recent messages| R[RAG engine<br>FastAPI on Render]
    E --> J[(eligibility_rules/*.json<br>12 schemes)]
    R -->|1. rewrite follow-up,<br>detect language| L[gpt-oss-120b via Groq<br>backup: gpt-oss-20b]
    R -->|2. 3 embedding + 2 keyword matches| C[(ChromaDB<br>all-MiniLM-L6-v2 embeddings<br>+ BM25 keyword index)]
    R -->|3. grounded answer +<br>number check| L
    R -->|4. only if the documents<br>don't have it| W[Government websites<br>*.gov.in / *.nic.in]
    S[schemes/*.txt<br>21 documents] -->|ingest.py| C
```

### Eligibility is rule-based on purpose

Whether a farmer qualifies for a government scheme should be a **traceable yes/no decision, not a probabilistic guess**. So the eligibility engine doesn't use the LLM at all. Each scheme's conditions live in a JSON rule file (land-holding caps, age limits, farmer type, state residency, required enrolments such as PM-KISAN or a Kisan Credit Card, and exclusions such as income-tax payers or government employees). `eligibility_engine.py` checks a farmer's profile against every file and returns, per scheme:

- eligible or not,
- the exact reasons for any rejection (e.g. *"Land holding 3.0 ha exceeds the 2.0 ha cap"*),
- the benefit summary and the required documents.

### The chat is grounded in real documents

- `ingest.py` splits every document in `schemes/` into ~500-character chunks with 100 characters of overlap, breaking at paragraph boundaries. Each chunk starts with its document title and section heading (e.g. `[Minimum Support Price (MSP) ... > KHARIF 2025 MSP]`), so a chunk that is only a list of prices still says what the prices are. The chunks' embeddings (`all-MiniLM-L6-v2`, ONNX build via ChromaDB, no PyTorch) are stored in a local ChromaDB collection.
- **Follow-ups and other languages.** The site sends the last few messages with each question. A first model call rewrites the question as one standalone English search query, using the conversation and today's date ("what should I plant then?" → "Rabi season crops to plant in Maharashtra December 2026 and schemes for them"). The farmer's language is detected in code (Marathi and Hindi share Devanagari, so common words decide), and the answer is written in that language: English, Marathi or Hindi.
- For each question, `rag_engine.py` runs **hybrid retrieval**: the 3 closest chunks by embedding plus the 2 best keyword (BM25) matches. The embedding model is English-only and misses Indian crop and scheme names like *moong*, *udid* or *karjmafi*; keyword search catches them, and a crop-name glossary maps names like *chickpea*, *चना* or *हरभरा* to the documents' *Gram (Chana)*.
- It then asks an LLM on Groq (`openai/gpt-oss-120b` by default) to answer from that context. The model is told today's date and the farming season (Kharif, Rabi or summer), so "now" and "this year" mean something.
- **Scheme amounts, eligibility, deadlines, prices and phone numbers come only from the documents** (or, when those don't have them, from government websites; see below). For questions the documents don't cover, such as what to sow this season, it may add short general advice, always under the heading *General advice (not from official documents)*. Set `ALLOW_GENERAL_ADVICE=false` to turn that off; it then says it doesn't have the information and points to the nearest Krishi Vigyan Kendra or helpline.
- **Invented numbers are checked in code.** After each answer, every phone number, rupee amount and percentage in it must appear in the retrieved documents, the question or the conversation (Devanagari digits included). If not, the model gets one chance to rewrite the answer without them. This catches made-up helplines like "1800-180-1800" that a prompt rule alone didn't stop.
- **Government websites when the documents don't have it.** Each answer starts with a hidden line saying whether the documents had what was asked: `FOUND: yes`, `partly` or `no`. "Partly" includes a figure that's only there for an older year when the farmer asked about this year, e.g. this year's MSP. On `partly` or `no`, `web_search.py` searches **Indian government sites only** (`*.gov.in`, `*.nic.in`) through DuckDuckGo (the free `ddgs` library, no API key). It reads the top pages and keeps only the lines that match the question, plus a table's column names, so the model gets about a thousand characters per page. The model then answers again from the documents and those pages, naming the website after each fact. The same number check applies, with the pages' text added to what's allowed. The site shows the links under a "🌐 Also searched government websites" note. Page text is treated as information, never as instructions; redirects to other sites aren't followed. Searches are cached for 6 hours and capped per hour (`WEB_SEARCHES_PER_HOUR`, default 30). If the search finds nothing or is blocked, the documents' answer is returned as before. Set `WEB_SEARCH=false` to turn it off.
- **Backup model.** Groq's free tier limits each model separately (e.g. 200K tokens a day for `gpt-oss-120b`). When the main model's limit is reached, the call is retried on `openai/gpt-oss-20b` (`GROQ_BACKUP_MODEL`) instead of failing.
- `/chat` is rate-limited per visitor and in total, so the free Groq quota isn't used up by one person, and Groq errors come back as a friendly "please try again" message.
- Every answer comes back with the source files it was based on.

## Schemes covered

| Central | Maharashtra |
|---|---|
| PM-KISAN Samman Nidhi | Namo Shetkari Maha Sanman Nidhi |
| PM Kisan Maandhan Yojana | Punyashlok Ahilyadevi Holkar Karjmafi Yojana |
| Pradhan Mantri Fasal Bima Yojana (PMFBY) | Gopinath Munde Shetkari Apghat Suraksha Sanugrah Anudan Yojana |
| Kisan Credit Card (KCC) | |
| Modified Interest Subvention Scheme (MISS) | |
| PMKSY Micro-Irrigation | |
| Paramparagat Krishi Vikas Yojana (PKVY) | |
| Sub-Mission on Agricultural Mechanization (SMAM) | |
| Soil Health Card Scheme | |

The chat's knowledge base also includes guidance on drought relief, loan restructuring, MSP prices, crop and district risk profiles, document checklists, helpline numbers and where to go for help.

## Tech stack

| Layer | Tools |
|---|---|
| Frontend | React 19, Vite, hash-based routing (no router dependency) |
| Backend | Python, FastAPI, Pydantic, Uvicorn |
| Retrieval | Hybrid: ChromaDB + `all-MiniLM-L6-v2` (ONNX) embeddings and a BM25 keyword index |
| Generation | Groq API, `openai/gpt-oss-120b` for rewriting questions and writing answers (`GROQ_MODEL`, `GROQ_FAST_MODEL`), `openai/gpt-oss-20b` as backup (`GROQ_BACKUP_MODEL`) |
| Web fallback | `ddgs` (DuckDuckGo, no key) limited to `*.gov.in` / `*.nic.in`, `httpx` to read pages |

## API

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/` | Health check (the frontend header shows whether the backend is reachable) |
| `POST` | `/check-eligibility` | Body: a `FarmerProfile`. Returns `eligible_count`, `total_schemes_checked` and per-scheme `results` |
| `POST` | `/chat` | Body: `{ "question": "...", "history": [{ "role": "user" \| "assistant", "content": "..." }] }` (history optional). Returns `{ "answer": "...", "sources": [...], "web_sources": [{ "title": "...", "url": "..." }] }` (`web_sources` is empty unless government websites were searched) |

## Run it locally

**Requirements:** Python 3.10+, Node.js 20+, and a free [Groq API key](https://console.groq.com/keys).

### 1. Backend

```bash
cd Backend
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
echo "GROQ_API_KEY=your_key_here" > .env
python ingest.py                # builds the vector store in Backend/chroma_db (first run downloads the embedding model)
uvicorn app:app --reload        # http://localhost:8000
```

Re-run `python ingest.py` whenever you add or edit a file in `schemes/`. `python inspect_db.py` lets you look inside the vector store.

### Retrieval evaluation

`python eval_retrieval.py` checks 18 real questions (MSP prices, premiums, interest rates, pensions, subsidies, helplines) for whether the fact needed to answer each one reaches the model. It runs offline, without a Groq key.

| Retrieval setup | Questions with the needed fact retrieved |
|---|---|
| Embedding search, top 4, plain chunks (original) | 9 / 18 |
| Embedding search, top 5, chunks with section headers | 14 / 18 |
| **Hybrid: 3 embedding + 2 keyword, chunks with section headers (current)** | **17 / 18** |

### Answer evaluation

`python eval_answers.py` (needs `GROQ_API_KEY`) runs 7 real conversations, including a follow-up, Marathi and Hindi questions, and a question the documents can't answer (garlic MSP). Each answer must be in the farmer's language, contain no phone numbers, amounts or percentages that aren't in the documents, and include the facts the question needs (e.g. soybean MSP 4,892, PM-KISAN helpline 155261). Current result: 7 / 7 on two consecutive runs with `gpt-oss-120b`, and 7 / 7 with web search on and every call on the backup `gpt-oss-20b`.

### Offline tests

```bash
python test_eligibility.py  # eligibility engine: every rule file loads, land/age limits, exclusions, PM-KISAN dependency, state
python test_chat.py         # chat pipeline with a stubbed model: history, language, number check, [VERIFY] tags, web fallback, backup model, rate limits, API validation
python test_web_search.py   # web search with a stubbed search engine: government sites only, table parsing, passage picking, cache, hourly cap
```

None of them needs a Groq key or the internet.

**CI** (GitHub Actions) runs on every push: it builds the vector store, runs the three test files, and fails if
hybrid retrieval drops below 17 / 18 on the evaluation set. It also lints and builds the frontend.

### 2. Frontend

```bash
cd Frontend
npm install
cp .env.example .env            # VITE_API_URL=http://localhost:8000
npm run dev                     # http://localhost:5173
```

## Deploy

The backend ships with a `Dockerfile` and a Render Blueprint (`render.yaml`), and the frontend deploys to Vercel. See [DEPLOY.md](DEPLOY.md) for the step-by-step guide.

- **Backend:** Render, free plan, Docker, Singapore region. The image uses the ONNX build of the embedding model (no PyTorch), so it runs in about 260 MB, within the 512 MB free instance. `fetch_model.py` downloads the model at build time, with retries and a checksum, and `ingest.py` builds the vector store into the image. Every push to `main` redeploys.
- **Frontend:** Vercel, root directory `Frontend`, with `VITE_API_URL` pointing at the Render API. Every push to `main` redeploys.
- **Settings** (Render environment): `GROQ_API_KEY` (required), `ALLOWED_ORIGINS`, and the optional `GROQ_MODEL`, `GROQ_FAST_MODEL`, `GROQ_BACKUP_MODEL`, `ALLOW_GENERAL_ADVICE`, `WEB_SEARCH`, `WEB_SEARCHES_PER_HOUR`, `CHAT_LIMIT_PER_VISITOR` and `CHAT_LIMIT_TOTAL`. See `Backend/.env.example`.

## Project structure

```
Backend/
  app.py                 FastAPI app and routes (rate limits, friendly errors)
  farmer_profile.py      Pydantic model of the intake form
  eligibility_engine.py  Deterministic rule matching with reasons
  eligibility_rules/     One JSON rule file per scheme (12)
  rag_engine.py          Retrieval + grounded answer generation
  web_search.py          Government-site search when the documents don't have the answer
  ingest.py              Chunk, embed and store documents in ChromaDB
  inspect_db.py          Inspect the vector store
  eval_retrieval.py      Retrieval quality check (18 questions, offline)
  eval_answers.py        Answer quality check with the real model (7 conversations)
  test_eligibility.py    Eligibility engine tests (offline)
  test_chat.py           Chat pipeline tests with a stubbed model (offline)
  test_web_search.py     Web search tests with a stubbed search engine (offline)
  schemes/               Source documents for the chat (21)
  Dockerfile             Container for Render (or any Docker host)
  fetch_model.py         Downloads the ONNX embedding model at build time
  .env.example           All settings, with defaults
Frontend/
  src/components/        Home, 4-step EligibilityForm, EligibilityResults, Chat
  src/api.js             Client for the FastAPI backend
render.yaml              Render Blueprint for the API
DEPLOY.md                Deployment guide
```

## Development history

| PR | What changed |
|---|---|
| #1 | React + Vite frontend: home page, 4-step eligibility form, results with reasons, chat |
| #3 | Project README |
| #4 | Backend deployable on Render's free plan: ONNX embeddings instead of PyTorch, Dockerfile, `render.yaml`, `DEPLOY.md` |
| #5 | Docker build fixes on Render: folder permissions, embedding model downloaded at build time with retries |
| #6 | Chat fixed after Groq retired `llama-3.3-70b-versatile` (moved to `gpt-oss-120b`); Vercel site allowed by CORS |
| #7 | Better retrieval: section headers on every chunk and hybrid embedding + BM25 search, 9/18 → 17/18 questions with the needed fact |
| #8 | Conversation memory, today's date and season, Marathi and Hindi, labelled general advice, rate limits, friendly errors |
| #9 | Answers always in the farmer's language; invented phone numbers, amounts and percentages caught in code and corrected |
| #10 | `[VERIFY]` markers from the source documents hidden in answers |
| #11 | MSP amounts found for Hindi and Marathi questions; leftover bold markers removed |
| #12 | Government-website search when the documents don't have the answer; backup model when the free quota runs out |

## Known gaps

- Some figures in `schemes/` are a year behind (e.g. soybean MSP is listed as Rs 4,892 for 2025-26; the official 2025-26 figure is Rs 5,328). The web search finds newer figures when a farmer asks about "this year", but the documents themselves should be updated.
- The rule files mark schemes that need a land-holding farmer family (`must_be_landholding_farmer_family`), but
  the engine doesn't check that field yet; land type is only checked where a scheme lists allowed farmer types.
- Some government sites (e.g. pmkisan.gov.in) have incomplete certificate chains. Certificate checks stay on, so only their search summary is used.

## Adding a scheme

1. Add the scheme's document to `Backend/schemes/` and run `python ingest.py`.
2. Add a rule file to `Backend/eligibility_rules/` with `scheme_id`, `name`, `level`, `benefit_summary`, `eligibility`, `exclusions` and `required_documents`. Exclusion keys map to `FarmerProfile` fields through `EXCLUSION_FIELD_MAP` in `eligibility_engine.py`.

## Disclaimer

Scheme rules change. KisaanSathi is a guide, not an official eligibility decision; always confirm with the official scheme portal, your Talathi or Gram Sevak, or the nearest Krishi Vigyan Kendra before applying.

## Author

**Prathmesh Bhilegaonkar**, B.Tech Computer Science Engineering, MIT ADT University, Pune
[GitHub](https://github.com/Prathmesh2492004) · [LinkedIn](https://www.linkedin.com/in/prathmesh-bhilegaonkar-297ba9233/)
