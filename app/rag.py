import re
from pathlib import Path

import chromadb

from chromadb.utils import embedding_functions

ROOT = Path(__file__).resolve().parent.parent
POLICY_FILE = ROOT / "data" / "policies.md"
CHROMA_DIR = ROOT / "data" / "chroma"
COLLECTION = "policies"

MAX_DISTANCE = 0.85   
MARGIN = 0.20         

_embed_fn = None
_client = None


def _embedder():
    global _embed_fn
    if _embed_fn is None:
        _embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name="all-MiniLM-L6-v2"
        )
    return _embed_fn


def _chroma():
    global _client
    if _client is None:
        CHROMA_DIR.mkdir(parents=True, exist_ok=True)
        _client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    return _client


def load_chunks():

    text = POLICY_FILE.read_text(encoding="utf-8")
    chunks = []
    for section in re.split(r"^# ", text, flags=re.M):
        if not section.strip():
            continue
        title, _, body = section.strip().partition("\n")
        for para in body.split("\n\n"):
            para = para.strip()
            if para:
                chunks.append((title.strip(), f"{title.strip()}: {para}"))
    return chunks


def build_index():

    client = _chroma()
    try:
        client.delete_collection(COLLECTION)
    except Exception:
        pass
    col = client.create_collection(
        COLLECTION, embedding_function=_embedder(), metadata={"hnsw:space": "cosine"}
    )
    chunks = load_chunks()
    col.add(
        ids=[f"p{i}" for i in range(len(chunks))],
        documents=[c[1] for c in chunks],
        metadatas=[{"title": c[0]} for c in chunks],
    )
    return len(chunks)


def get_collection():
    return _chroma().get_collection(COLLECTION, embedding_function=_embedder())


def search(query, k=4):
    res = get_collection().query(query_texts=[query], n_results=k)
    docs, dists = res["documents"][0], res["distances"][0]
    if not docs:
        return "No relevant policy found."
    best = dists[0]
    kept = [d for d, s in zip(docs, dists) if s <= MAX_DISTANCE and s <= best + MARGIN]
    if not kept:
        return "No relevant policy found."
    return "\n\n".join(kept)
