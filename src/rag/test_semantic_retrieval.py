import json
import urllib.request
from pathlib import Path
from qdrant_client import QdrantClient

ROOT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
DB_DIR = ROOT / "data/database/qdrant_prototype"

COLLECTION = "hindi_textbook_prototype"
MODEL = "bge-m3"

QUESTIONS = [
    "किसकी मिट्टी में हम उगे और किसमें हमें दाना-पानी मिला?",
    "इस हिंदी पाठ्यपुस्तक का नाम क्या है?",
    "कविता में माता-पिता और बंधुओं के बारे में क्या कहा गया है?"
]

def embed_query(question):
    body = json.dumps({
        "model": MODEL,
        "input": question
    }).encode("utf-8")

    request = urllib.request.Request(
        "http://localhost:11434/api/embed",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    with urllib.request.urlopen(request, timeout=180) as response:
        result = json.loads(response.read().decode("utf-8"))

    return result["embeddings"][0]


def main():
    client = QdrantClient(path=str(DB_DIR))

    try:
        for question in QUESTIONS:
            print("\n" + "=" * 65)
            print("QUESTION:", question)
            print("-" * 65)

            vector = embed_query(question)

            results = client.query_points(
                collection_name=COLLECTION,
                query=vector,
                limit=3,
                with_payload=True
            ).points

            if not results:
                print("No matching passages found.")
                continue

            for rank, result in enumerate(results, 1):
                payload = result.payload or {}

                print(f"\nRESULT {rank}")
                print("Score:", round(result.score, 4))
                print("Page:", payload.get("page_number"))
                print("Block:", payload.get("block_order"))
                print("Category:", payload.get("label"))
                print("Text:")
                print(payload.get("text", ""))

        print("\n========== RETRIEVAL TEST COMPLETE ==========")

    finally:
        client.close()


if __name__ == "__main__":
    main()
