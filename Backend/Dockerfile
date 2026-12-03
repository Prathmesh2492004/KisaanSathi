# Container for the KisaanSathi API, ready for Hugging Face Spaces (Docker SDK)
# or any host that runs Docker. The vector store and embedding model are
# built into the image, so the app starts without downloading anything.
FROM python:3.11-slim

RUN useradd -m -u 1000 user
WORKDIR /app

# CPU-only PyTorch keeps the image far smaller than the default CUDA build.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=user . .
USER user
ENV HOME=/home/user \
    HF_HOME=/home/user/.cache/huggingface

# Build the ChromaDB index from schemes/ (also downloads all-MiniLM-L6-v2).
RUN python ingest.py

# Hugging Face Spaces expects port 7860; other hosts can override PORT.
ENV PORT=7860
EXPOSE 7860
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT}"]
