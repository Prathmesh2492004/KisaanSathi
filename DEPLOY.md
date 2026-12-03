# Deploying KisaanSathi

Both parts can be hosted for free:

| Part | Host | Why |
|---|---|---|
| Backend (FastAPI + ChromaDB + embeddings) | **Hugging Face Spaces** (Docker) | The free tier has enough memory for sentence-transformers, which small free web hosts usually don't |
| Frontend (React + Vite) | **Vercel** | Free static hosting, redeploys on every push |

You need a free [Groq API key](https://console.groq.com/keys), a [Hugging Face](https://huggingface.co/join) account and a [Vercel](https://vercel.com/signup) account (sign in with GitHub).

## 1. Backend on Hugging Face Spaces

1. On Hugging Face, choose **New Space**. Name it `kisaansathi-api`, pick **Docker** → **Blank**, hardware **CPU basic (free)**, visibility **Public**.
2. Upload everything inside `Backend/` (including `Dockerfile`, `schemes/` and `eligibility_rules/`) to the root of the Space. Don't upload `.env` or `chroma_db/`.
3. Replace the Space's `README.md` with this header so the Space uses the right port:

   ```markdown
   ---
   title: KisaanSathi API
   emoji: 🌾
   colorFrom: green
   colorTo: yellow
   sdk: docker
   app_port: 7860
   ---
   ```

4. In the Space, open **Settings → Variables and secrets** and add:
   - Secret `GROQ_API_KEY` = your Groq key
   - Variable `ALLOWED_ORIGINS` = your Vercel URL from step 2 (add it after the frontend is live, then restart the Space)
5. Wait for the build to finish. It builds the ChromaDB index into the image, so it takes a few minutes.
6. Your API is at `https://<your-hf-username>-kisaansathi-api.hf.space`. Opening it should show `{"status": "Kisaan RAG backend is running"}`.

Free Spaces go to sleep after a period of no traffic, so the first request after that takes a little longer.

## 2. Frontend on Vercel

1. In Vercel, choose **Add New → Project** and import this GitHub repo.
2. Set **Root Directory** to `Frontend`. Vercel detects Vite automatically.
3. Under **Environment Variables**, add `VITE_API_URL` = your Space URL from step 1.6.
4. Deploy. You'll get a URL like `https://kisaansathi.vercel.app`.
5. Go back to the Space and set `ALLOWED_ORIGINS` to that URL (step 1.4), then restart the Space.

## 3. Check it

- Open the Vercel URL, fill in the eligibility form and check that results appear.
- Ask a question in the chat and check that the answer shows its sources.
- If the browser console shows a CORS error, `ALLOWED_ORIGINS` doesn't exactly match the Vercel URL (check `https` and that there's no path).

## Running with Docker anywhere else

```bash
cd Backend
docker build -t kisaansathi-api .
docker run -p 8000:8000 -e PORT=8000 -e GROQ_API_KEY=... -e ALLOWED_ORIGINS=http://localhost:5173 kisaansathi-api
```
