import json
import urllib.request
import uuid
from pathlib import Path

from qdrant_client import QdrantClient, models

ROOT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
DATA = ROOT / "data/processed/rag_prototype/chunks_v2.jsonl"
DB = ROOT / "data/database/qdrant_prototype"

COLLECTION = "hindi_textbook_prototype_v2"

def embed(texts):
    body = json.dumps({
        "model": "bge-m3",
        "input": texts
    }).encode("utf-8")

    req = urllib.request.Request(
        "http://localhost:11434/api/embed",
        data=body,
        headers={"Content-Type": "application/json"}
    )

    with urllib.request.urlopen(req, timeout=180) as response:
        vectors = json.loads(response.read())["embeddings"]

    if len(vectors) != len(texts) or any(len(v) != 1024 for v in vectors):
        raise RuntimeError("Embedding validation failed.")

    return vectors


def main():
    chunks = [
        json.loads(line)
        for line in DATA.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    vectors = embed([c["text"] for c in chunks])

    client = QdrantClient(path=str(DB))

    try:
        if not client.collection_exists(COLLECTION):
            client.create_collection(
                collection_name=COLLECTION,
                vectors_config=models.VectorParams(
                    size=1024,
                    distance=models.Distance.COSINE
                )
            )

        points = []

        for chunk, vector in zip(chunks, vectors):
            points.append(models.PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, chunk["chunk_id"])),
                vector=vector,
                payload={
                    "chunk_id": chunk["chunk_id"],
                    "text": chunk["text"],
                    **chunk["metadata"]
                }
            ))

        client.upsert(
            collection_name=COLLECTION,
            points=points,
            wait=True
        )

        info = client.get_collection(COLLECTION)
        print("========== V2 INDEX COMPLETE ==========")
        print("Collection:", COLLECTION)
        print("Expected points:", len(chunks))
        print("Stored points:", info.points_count)

    finally:
        client.close()


if __name__ == "__main__":
    main()
