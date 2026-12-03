# Container for the KisaanSathi API. Runs on Render's free tier or any host
# that runs Docker. The vector store and embedding model are built into the
# image, so the app starts without downloading anything.
FROM python:3.11-slim

RUN useradd -m -u 1000 user
WORKDIR /app

# Embeddings use ChromaDB's ONNX build of all-MiniLM-L6-v2, so no PyTorch is
# needed and the app fits in a 512 MB instance.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=user . .
USER user
ENV HOME=/home/user

# Build the ChromaDB index from schemes/ (also downloads the ONNX model).
RUN python ingest.py

# Render (and most hosts) set PORT; 8000 is the local default.
ENV PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT}"]
