import json
import urllib.request
import uuid
from pathlib import Path

from qdrant_client import QdrantClient, models

ROOT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
DATA_FILE = ROOT / "data/processed/rag_prototype/chunks.jsonl"
DB_DIR = ROOT / "data/database/qdrant_prototype"

OLLAMA_URL = "http://localhost:11434/api/embed"
EMBED_MODEL = "bge-m3"
COLLECTION = "hindi_textbook_prototype"
VECTOR_SIZE = 1024

def embed_texts(texts):
    body = json.dumps({
        "model": EMBED_MODEL,
        "input": texts
    }).encode("utf-8")

    request = urllib.request.Request(
        OLLAMA_URL,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    with urllib.request.urlopen(request, timeout=180) as response:
        result = json.loads(response.read().decode("utf-8"))

    vectors = result["embeddings"]

    if len(vectors) != len(texts):
        raise RuntimeError("Embedding count does not match input count.")

    for vector in vectors:
        if len(vector) != VECTOR_SIZE:
            raise RuntimeError(
                f"Unexpected vector dimension: {len(vector)}"
            )

    return vectors


def main():
    if not DATA_FILE.exists():
        raise FileNotFoundError(DATA_FILE)

    chunks = [
        json.loads(line)
        for line in DATA_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    if not chunks:
        raise RuntimeError("No chunks found.")

    print("Loaded chunks:", len(chunks))

    texts = [chunk["text"] for chunk in chunks]

    print("Generating BGE-M3 embeddings...")
    vectors = embed_texts(texts)
    print("Embeddings generated:", len(vectors))

    DB_DIR.mkdir(parents=True, exist_ok=True)

    client = QdrantClient(path=str(DB_DIR))

    try:
        if not client.collection_exists(COLLECTION):
            client.create_collection(
                collection_name=COLLECTION,
                vectors_config=models.VectorParams(
                    size=VECTOR_SIZE,
                    distance=models.Distance.COSINE
                )
            )
            print("Created collection:", COLLECTION)
        else:
            print("Using existing collection:", COLLECTION)

        points = []

        for chunk, vector in zip(chunks, vectors):
            point_id = str(
                uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    chunk["chunk_id"]
                )
            )

            payload = {
                "chunk_id": chunk["chunk_id"],
                "text": chunk["text"],
                **chunk["metadata"]
            }

            points.append(
                models.PointStruct(
                    id=point_id,
                    vector=vector,
                    payload=payload
                )
            )

        client.upsert(
            collection_name=COLLECTION,
            points=points,
            wait=True
        )

        info = client.get_collection(COLLECTION)

        print("\n========== QDRANT INDEXING COMPLETE ==========")
        print("Collection:", COLLECTION)
        print("Stored points:", info.points_count)
        print("Vector dimension:", VECTOR_SIZE)
        print("Database:", DB_DIR)

    finally:
        client.close()


if __name__ == "__main__":
    main()
