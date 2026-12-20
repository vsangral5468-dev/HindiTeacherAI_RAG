from __future__ import annotations

import argparse
import json

from qdrant_client import QdrantClient, models

from src.rag_v2 import config


def validate_existing(client: QdrantClient) -> dict:
    info = client.get_collection(config.COLLECTION)
    vectors = info.config.params.vectors
    if isinstance(vectors, dict) or not hasattr(vectors, "size"):
        raise RuntimeError("Target collection must use one unnamed dense vector.")
    distance = getattr(vectors.distance, "value", str(vectors.distance)).lower()
    if vectors.size != config.VECTOR_SIZE or distance != "cosine":
        raise RuntimeError(
            f"Existing target collection is incompatible: size={vectors.size}, "
            f"distance={distance}; expected size={config.VECTOR_SIZE}, distance=cosine."
        )
    return {
        "collection": config.COLLECTION,
        "vector_size": vectors.size,
        "distance": distance,
        "points_count": info.points_count,
        "created": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Prepare only the dedicated RAG V2 Qdrant collection. Default is read-only."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Create the configured collection only if the existing dedicated store has no collections.",
    )
    args = parser.parse_args()

    path = config.QDRANT_DIR
    if not path.is_dir():
        raise RuntimeError(
            f"Dedicated Qdrant directory does not exist: {path}. "
            "Create/restore the project data directory separately; this tool will not create paths."
        )

    # A read-only dry-run must not initialize an empty local Qdrant store.
    # QdrantClient may create metadata/lock files even when only listing.
    meta_file = path / "meta.json"
    if not meta_file.is_file():
        unexpected = [item.name for item in path.iterdir() if item.name != ".lock"]
        if unexpected:
            raise RuntimeError(
                "Qdrant directory has files but no meta.json; refusing to interpret "
                f"its state automatically: {unexpected}."
            )
        if not args.apply:
            print(json.dumps({
                "status": "DRY_RUN_READY",
                "qdrant_directory": str(path),
                "collection": config.COLLECTION,
                "vector_size": config.VECTOR_SIZE,
                "distance": "cosine",
                "existing_collections": [],
                "qdrant_store_opened": False,
                "writes": False,
            }, indent=2))
            return

    client = QdrantClient(path=str(path))
    try:
        names = [item.name for item in client.get_collections().collections]
        if config.COLLECTION in names:
            result = validate_existing(client)
            result["status"] = "ALREADY_PRESENT_COMPATIBLE"
            result["writes"] = False
            print(json.dumps(result, indent=2))
            return

        if names:
            raise RuntimeError(
                "Refusing to create the target collection because this Qdrant directory "
                f"already contains other collections: {names}. No collection was created."
            )

        proposal = {
            "status": "READY_TO_CREATE" if args.apply else "DRY_RUN_READY",
            "qdrant_directory": str(path),
            "collection": config.COLLECTION,
            "vector_size": config.VECTOR_SIZE,
            "distance": "cosine",
            "existing_collections": names,
            "writes": bool(args.apply),
        }
        if not args.apply:
            print(json.dumps(proposal, indent=2))
            return

        client.create_collection(
            collection_name=config.COLLECTION,
            vectors_config=models.VectorParams(
                size=config.VECTOR_SIZE,
                distance=models.Distance.COSINE,
            ),
        )
        result = validate_existing(client)
        result["status"] = "CREATED_AND_VERIFIED"
        result["writes"] = True
        print(json.dumps(result, indent=2))
    finally:
        client.close()


if __name__ == "__main__":
    main()
