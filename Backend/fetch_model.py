"""
fetch_model.py

Downloads the ONNX all-MiniLM-L6-v2 model into ChromaDB's cache folder,
with retries and a long read timeout. ChromaDB's own downloader gives up
after a short timeout on slow connections; once the archive is in place
with the right checksum, ChromaDB uses it instead of downloading again.

Used by the Dockerfile; you don't need to run it locally.
"""

import hashlib
import sys
import time
import urllib.request
from pathlib import Path

# Must match chromadb.utils.embedding_functions.ONNXMiniLM_L6_V2
URL = "https://chroma-onnx-models.s3.amazonaws.com/all-MiniLM-L6-v2/onnx.tar.gz"
SHA256 = "913d7300ceae3b2dbc2c50d1de4baacab4be7b9380491c27fab7418616a16ec3"
DEST = Path.home() / ".cache" / "chroma" / "onnx_models" / "all-MiniLM-L6-v2" / "onnx.tar.gz"

ATTEMPTS = 5
READ_TIMEOUT_SECONDS = 120


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main():
    DEST.parent.mkdir(parents=True, exist_ok=True)
    if DEST.exists() and sha256_of(DEST) == SHA256:
        print("Model already present.")
        return

    for attempt in range(1, ATTEMPTS + 1):
        try:
            print(f"Downloading model (attempt {attempt}/{ATTEMPTS}) ...")
            with urllib.request.urlopen(URL, timeout=READ_TIMEOUT_SECONDS) as resp, open(DEST, "wb") as out:
                while chunk := resp.read(1 << 20):
                    out.write(chunk)
            if sha256_of(DEST) == SHA256:
                print("Model downloaded and verified.")
                return
            print("Checksum mismatch, retrying.")
        except OSError as e:
            print(f"Download failed: {e}")
        time.sleep(5 * attempt)

    sys.exit("Could not download the embedding model.")


if __name__ == "__main__":
    main()
