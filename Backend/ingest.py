"""
ingest.py

Reads every .txt file inside schemes/, splits each into overlapping chunks,
generates embeddings using all-MiniLM-L6-v2 (ONNX, CPU-only), and stores
everything in a persistent ChromaDB collection on disk.

Run this once initially, and again any time you add or edit files in schemes/.

Usage:
    python ingest.py
"""

import os
import glob
from dotenv import load_dotenv
import chromadb
from chromadb.utils import embedding_functions

load_dotenv()

SCHEMES_DIR = os.path.join(os.path.dirname(__file__), "schemes")
CHROMA_DB_DIR = os.path.join(os.path.dirname(__file__), "chroma_db")
COLLECTION_NAME = "kisaan_schemes"

CHUNK_SIZE = 500      # target characters per chunk
CHUNK_OVERLAP = 100   # characters carried over into the next chunk for context continuity


def document_title(text, filename):
    """First line of the file, without a leading 'SCHEME NAME:' label."""
    first_line = text.strip().splitlines()[0].strip() if text.strip() else ""
    if first_line.upper().startswith("SCHEME NAME:"):
        first_line = first_line.split(":", 1)[1].strip()
    return first_line or filename


def section_heading(line):
    """Return the heading text if `line` is a section heading such as
    'KHARIF 2025 MSP (Central Government Announced):' or 'BENEFIT:'.
    Headings are written in capitals (anything in brackets may be mixed case)."""
    line = line.strip()
    if not (3 <= len(line) <= 90):
        return None
    head = line.split("(", 1)[0].rstrip(": ").strip()
    if len(head) < 3 or not any(c.isalpha() for c in head) or head != head.upper():
        return None
    if not (line.endswith(":") or line == line.upper()):
        return None
    if head.startswith(("SCHEME NAME", "SOURCE", "LAST VERIFIED", "VERSION")):
        return None
    return line.rstrip(":").strip()


def chunk_text(text, title="", chunk_size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    """Split text into overlapping chunks, breaking at paragraph boundaries
    where possible so we don't cut a sentence in half.

    Each chunk starts with a context line naming the document and the
    section(s) it comes from, e.g. "Minimum Support Price (MSP) ... >
    KHARIF 2025 MSP". Without it, a chunk that is only a list of prices
    doesn't say what the prices are, so retrieval can't match it to a
    question like "MSP for moong" and the model can't tell which season
    the numbers belong to."""
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks = []
    current = ""
    section = ""           # heading in effect at the current paragraph
    chunk_sections = []    # headings covering the chunk being built

    def finish(body, sections):
        context = " > ".join([title] + sections) if title else " > ".join(sections)
        return f"[{context}]\n{body.strip()}" if context else body.strip()

    for para in paragraphs:
        if len(current) + len(para) > chunk_size and current:
            chunks.append(finish(current, chunk_sections))
            current = current[-overlap:]
            chunk_sections = [section] if section else []

        # A paragraph that starts with a heading belongs to that new section.
        for line in para.splitlines():
            heading = section_heading(line)
            if heading and heading != title:
                section = heading
                if section not in chunk_sections:
                    chunk_sections.append(section)
        if not chunk_sections and section:
            chunk_sections = [section]

        current += para + "\n\n"

    if current.strip():
        chunks.append(finish(current, chunk_sections))

    return chunks


def load_documents():
    """Read every .txt file in schemes/ and return a list of (filename, text)."""
    filepaths = sorted(glob.glob(os.path.join(SCHEMES_DIR, "*.txt")))
    documents = []
    for path in filepaths:
        filename = os.path.basename(path)
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
        documents.append((filename, text))
    return documents


def main():
    print("Loading documents from schemes/ ...")
    documents = load_documents()
    print(f"Found {len(documents)} files.")

    if not documents:
        print("No .txt files found in schemes/. Add your files and re-run.")
        return

    print("Loading embedding model (all-MiniLM-L6-v2, downloads on first run) ...")
    embedding_fn = embedding_functions.ONNXMiniLM_L6_V2()

    client = chromadb.PersistentClient(path=CHROMA_DB_DIR)

    # Drop any existing collection so re-running ingest.py doesn't leave stale chunks
    try:
        client.delete_collection(COLLECTION_NAME)
    except Exception:
        pass

    collection = client.create_collection(
        name=COLLECTION_NAME,
        embedding_function=embedding_fn
    )

    all_ids, all_texts, all_metadatas = [], [], []

    for filename, text in documents:
        chunks = chunk_text(text, title=document_title(text, filename))
        print(f"  {filename}: {len(chunks)} chunks")
        for i, chunk in enumerate(chunks):
            all_ids.append(f"{filename}_{i}")
            all_texts.append(chunk)
            all_metadatas.append({"source": filename, "chunk_index": i})

    if not all_texts:
        print("No text extracted from files. Check that they aren't empty.")
        return

    collection.add(ids=all_ids, documents=all_texts, metadatas=all_metadatas)

    print(f"\nDone. Ingested {len(all_texts)} chunks from {len(documents)} files into '{COLLECTION_NAME}'.")
    print(f"Vector store saved at: {CHROMA_DB_DIR}")


if __name__ == "__main__":
    main()
