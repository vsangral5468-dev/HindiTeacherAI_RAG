from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")

SOURCE_ROOT = PROJECT / "data" / "processed_documents" / "native_extraction"
OUTPUT_ROOT = PROJECT / "data" / "processed_documents" / "visual_intelligence" / "inventory"

DOCUMENTS = {
    "DOC_ENGLISH_001": "English",
    "DOC_CHEMISTRY_001": "Chemistry",
    "DOC_BIOLOGY_001": "Biology",
}

try:
    from PIL import Image
    PILLOW_AVAILABLE = True
except ImportError:
    Image = None
    PILLOW_AVAILABLE = False


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_jsonl(path: Path, records: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as stream:
        for record in records:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def resolve_asset_path(raw_path, page_json: Path) -> Path | None:
    if not raw_path:
        return None

    candidate = Path(str(raw_path))

    if candidate.is_absolute():
        return candidate

    candidates = [
        PROJECT / candidate,
        page_json.parent / candidate,
        page_json.parent.parent / candidate,
    ]

    for item in candidates:
        if item.exists():
            return item.resolve()

    # Return the expected project-relative path for missing-file reporting.
    return (PROJECT / candidate).resolve()


def get_first(mapping: dict, names: tuple):
    for name in names:
        if name in mapping and mapping[name] is not None:
            return mapping[name]
    return None


def extract_placements(image_record: dict) -> list:
    placements = get_first(
        image_record,
        ("placements", "placement", "rects", "rectangles", "locations")
    )

    if isinstance(placements, list):
        return placements

    if isinstance(placements, dict):
        return [placements]

    # Some extraction records store the rectangle directly on the image.
    rect = get_first(
        image_record,
        ("bbox", "rect", "rectangle", "bbox_xyxy")
    )
    return [rect] if rect is not None else []


def image_metadata(path: Path) -> dict:
    result = {
        "width": None,
        "height": None,
        "format": path.suffix.lower().lstrip(".") or None,
        "mode": None,
        "dimensions_status": "not_checked",
    }

    if not PILLOW_AVAILABLE:
        result["dimensions_status"] = "pillow_not_installed"
        return result

    try:
        with Image.open(path) as img:
            result.update({
                "width": img.width,
                "height": img.height,
                "format": img.format,
                "mode": img.mode,
                "dimensions_status": "read_success",
            })
    except Exception as exc:
        result["dimensions_status"] = "read_failed"
        result["dimensions_error"] = str(exc)

    return result


def main():
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)

    asset_by_path = {}
    placements = []
    page_counts = Counter()
    document_counts = defaultdict(Counter)
    missing_assets = []
    unreadable_pages = []

    page_files_seen = 0
    image_references = 0

    for document_id, subject in DOCUMENTS.items():
        document_dir = SOURCE_ROOT / document_id

        if not document_dir.exists():
            print(f"[MISSING DOCUMENT FOLDER] {document_dir}")
            continue

        page_files = sorted(document_dir.glob("page_*.json"))

        for page_json in page_files:
            page_files_seen += 1

            try:
                with page_json.open("r", encoding="utf-8-sig") as stream:
                    page_data = json.load(stream)
            except Exception as exc:
                unreadable_pages.append({
                    "document_id": document_id,
                    "page_json": str(page_json),
                    "error": str(exc),
                })
                continue

            page_number = page_data.get("pdf_page_number")

            if page_number is None:
                # Fallback to the filename, e.g. page_0001.json.
                try:
                    page_number = int(page_json.stem.split("_")[-1])
                except ValueError:
                    page_number = None

            image_list = page_data.get("images", [])
            if not isinstance(image_list, list):
                continue

            for image_index, image_record in enumerate(image_list):
                if not isinstance(image_record, dict):
                    continue

                image_references += 1
                document_counts[document_id]["image_references"] += 1
                page_counts[(document_id, page_number)] += 1

                raw_asset_path = get_first(
                    image_record,
                    ("asset_path", "path", "file_path", "image_path")
                )
                asset_path = resolve_asset_path(raw_asset_path, page_json)

                xref = get_first(
                    image_record,
                    ("xref", "image_xref", "x_ref", "id")
                )

                base_record = {
                    "document_id": document_id,
                    "subject": subject,
                    "pdf_page_number": page_number,
                    "image_index_on_page": image_index,
                    "xref": xref,
                    "source_page_json": str(page_json.relative_to(PROJECT)),
                    "source_image_record": image_record,
                }

                placement_list = extract_placements(image_record)

                # Keep every placement separately, even when the asset repeats.
                if not placement_list:
                    placement_list = [None]

                for placement_index, placement in enumerate(placement_list):
                    placements.append({
                        **base_record,
                        "placement_index": placement_index,
                        "placement": placement,
                        "asset_path": str(asset_path) if asset_path else None,
                    })

                if asset_path is None or not asset_path.is_file():
                    missing_assets.append({
                        **base_record,
                        "asset_path": str(asset_path) if asset_path else None,
                        "status": "missing_asset_file",
                    })
                    document_counts[document_id]["missing_assets"] += 1
                    continue

                resolved_key = str(asset_path.resolve())

                if resolved_key not in asset_by_path:
                    try:
                        file_hash = sha256_file(asset_path)
                        file_size = asset_path.stat().st_size
                        metadata = image_metadata(asset_path)

                        asset_by_path[resolved_key] = {
                            "asset_id": None,
                            "asset_path": str(asset_path),
                            "relative_asset_path": (
                                str(asset_path.resolve().relative_to(PROJECT))
                                if asset_path.resolve().is_relative_to(PROJECT)
                                else str(asset_path)
                            ),
                            "sha256": file_hash,
                            "file_size_bytes": file_size,
                            "file_extension": asset_path.suffix.lower(),
                            **metadata,
                            "classification_status": "unclassified",
                            "first_seen_document_id": document_id,
                            "first_seen_subject": subject,
                            "first_seen_pdf_page": page_number,
                            "xref_values": [],
                            "reference_count": 0,
                        }
                    except Exception as exc:
                        missing_assets.append({
                            **base_record,
                            "asset_path": str(asset_path),
                            "status": "asset_read_error",
                            "error": str(exc),
                        })
                        document_counts[document_id]["asset_read_errors"] += 1
                        continue

                asset = asset_by_path[resolved_key]
                asset["reference_count"] += 1

                if xref is not None and str(xref) not in asset["xref_values"]:
                    asset["xref_values"].append(str(xref))

                document_counts[document_id]["valid_image_references"] += 1

    # Stable IDs are assigned after sorting paths.
    assets = sorted(
        asset_by_path.values(),
        key=lambda item: item["relative_asset_path"].lower()
    )

    for index, asset in enumerate(assets, start=1):
        asset["asset_id"] = f"VIS_ASSET_{index:06d}"

    # Link every placement to its unique asset record.
    asset_id_by_path = {
        str(Path(asset["asset_path"]).resolve()): asset["asset_id"]
        for asset in assets
    }

    for placement in placements:
        raw_path = placement.get("asset_path")
        if raw_path:
            resolved = str(Path(raw_path).resolve())
            placement["asset_id"] = asset_id_by_path.get(resolved)
        else:
            placement["asset_id"] = None

    # Identify identical file contents, without merging their file identities.
    hash_groups = defaultdict(list)
    for asset in assets:
        hash_groups[asset["sha256"]].append(asset["asset_id"])

    duplicate_groups = [
        {
            "sha256": file_hash,
            "asset_ids": ids,
            "duplicate_file_count": len(ids),
        }
        for file_hash, ids in sorted(hash_groups.items())
        if len(ids) > 1
    ]

    report = {
        "inventory_version": "1.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "project": str(PROJECT),
        "source_root": str(SOURCE_ROOT),
        "pillow_available": PILLOW_AVAILABLE,
        "documents_in_scope": DOCUMENTS,
        "page_json_files_seen": page_files_seen,
        "image_references_found": image_references,
        "unique_asset_file_paths": len(assets),
        "unique_content_hashes": len(hash_groups),
        "duplicate_content_groups": len(duplicate_groups),
        "duplicate_files_in_groups": sum(
            len(group["asset_ids"]) for group in duplicate_groups
        ),
        "placements_recorded": len(placements),
        "missing_or_unreadable_assets": len(missing_assets),
        "unreadable_page_json_files": len(unreadable_pages),
        "total_asset_bytes": sum(a["file_size_bytes"] for a in assets),
        "documents": {
            document_id: {
                "subject": DOCUMENTS[document_id],
                **dict(document_counts[document_id]),
            }
            for document_id in DOCUMENTS
        },
        "duplicate_groups": duplicate_groups,
        "page_image_reference_counts": [
            {
                "document_id": document_id,
                "pdf_page_number": page_number,
                "image_reference_count": count,
            }
            for (document_id, page_number), count in sorted(
                page_counts.items(),
                key=lambda item: (item[0][0], item[0][1] or 0)
            )
        ],
        "notes": [
            "An asset file and a PDF placement are different entities.",
            "Identical SHA-256 hashes indicate identical file bytes.",
            "No visual classification or educational meaning is inferred.",
            "Image references without placement data are retained.",
            "This inventory does not modify extraction or canonical source files.",
        ],
    }

    write_jsonl(OUTPUT_ROOT / "visual_assets.jsonl", assets)
    write_jsonl(OUTPUT_ROOT / "visual_placements.jsonl", placements)
    write_jsonl(OUTPUT_ROOT / "missing_assets.jsonl", missing_assets)

    with (OUTPUT_ROOT / "inventory_report.json").open(
        "w", encoding="utf-8"
    ) as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)

    with (OUTPUT_ROOT / "unreadable_pages.json").open(
        "w", encoding="utf-8"
    ) as stream:
        json.dump(unreadable_pages, stream, ensure_ascii=False, indent=2)

    print("\n========== VISUAL ASSET INVENTORY ==========")
    print(f"Page JSON files inspected : {page_files_seen}")
    print(f"Image references found    : {image_references}")
    print(f"Unique asset file paths   : {len(assets)}")
    print(f"Unique content hashes     : {len(hash_groups)}")
    print(f"Duplicate content groups  : {len(duplicate_groups)}")
    print(f"Placements recorded       : {len(placements)}")
    print(f"Missing/unreadable assets : {len(missing_assets)}")
    print(f"Unreadable page JSON      : {len(unreadable_pages)}")
    print(f"Pillow available          : {PILLOW_AVAILABLE}")
    print(f"Total asset size          : {report['total_asset_bytes']:,} bytes")

    print("\n--- BY DOCUMENT ---")
    for document_id, subject in DOCUMENTS.items():
        counts = document_counts[document_id]
        print(
            f"{subject:12} | "
            f"references={counts['image_references']} | "
            f"valid={counts['valid_image_references']} | "
            f"missing={counts['missing_assets']}"
        )

    print("\nOutput folder:")
    print(OUTPUT_ROOT)
    print("\nINVENTORY BUILD COMPLETE")


if __name__ == "__main__":
    main()

