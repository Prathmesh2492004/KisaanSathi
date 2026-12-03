# Deploying KisaanSathi

Both parts can be hosted for free:

| Part | Host | Why |
|---|---|---|
| Backend (FastAPI + ChromaDB + embeddings) | **Render** (Docker, free plan) | Embeddings use the ONNX build of all-MiniLM-L6-v2 (no PyTorch), so the API runs in about 260 MB and fits the 512 MB free instance |
| Frontend (React + Vite) | **Vercel** | Free static hosting, redeploys on every push |

You need a free [Groq API key](https://console.groq.com/keys), a [Render](https://render.com) account and a [Vercel](https://vercel.com/signup) account (sign in to both with GitHub).

## 1. Backend on Render

The repo includes `render.yaml`, a Render Blueprint that describes the service.

1. In Render, choose **New → Blueprint** and connect this GitHub repo.
2. Render reads `render.yaml` and asks for `GROQ_API_KEY`. Paste your Groq key there.
3. Create the Blueprint. The first build takes a few minutes because it builds the ChromaDB index into the image.
4. Your API is at `https://kisaansathi-api.onrender.com` (Render shows the exact URL). Opening it should show `{"status": "Kisaan RAG backend is running"}`.

Free Render services sleep after 15 minutes without traffic, so the first request after that takes up to about a minute.

## 2. Frontend on Vercel

1. In Vercel, choose **Add New → Project** and import this GitHub repo.
2. Set **Root Directory** to `Frontend`. Vercel detects Vite automatically.
3. Under **Environment Variables**, add `VITE_API_URL` = your Render URL from step 1.4.
4. Deploy. You'll get a URL like `https://kisaansathi.vercel.app`.
5. In Render, open the service's **Environment** tab and set `ALLOWED_ORIGINS` to that URL. Render redeploys on save.

## 3. Check it

- Open the Vercel URL, fill in the eligibility form and check that results appear.
- Ask a question in the chat and check that the answer shows its sources.
- If the browser console shows a CORS error, `ALLOWED_ORIGINS` doesn't exactly match the Vercel URL (check `https` and that there's no path).

## Running with Docker anywhere else

```bash
cd Backend
docker build -t kisaansathi-api .
docker run -p 8000:8000 -e GROQ_API_KEY=... -e ALLOWED_ORIGINS=http://localhost:5173 kisaansathi-api
```

Hugging Face Docker Spaces would also work, but they now need a PRO subscription.
