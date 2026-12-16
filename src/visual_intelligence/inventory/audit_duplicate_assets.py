import csv
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")

INVENTORY = (
    PROJECT / "data" / "processed_documents"
    / "visual_intelligence" / "inventory"
)

def read_jsonl(path):
    records = []
    with path.open("r", encoding="utf-8-sig") as stream:
        for line_number, line in enumerate(stream, start=1):
            if line.strip():
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"Invalid JSON at {path}, line {line_number}: {exc}"
                    )
    return records


def main():
    assets = read_jsonl(INVENTORY / "visual_assets.jsonl")
    placements = read_jsonl(INVENTORY / "visual_placements.jsonl")

    assets_by_hash = defaultdict(list)
    assets_by_id = {}

    for asset in assets:
        file_hash = asset.get("sha256")
        asset_id = asset.get("asset_id")

        if file_hash:
            assets_by_hash[file_hash].append(asset)

        if asset_id:
            assets_by_id[asset_id] = asset

    placements_by_asset = defaultdict(list)

    for placement in placements:
        asset_id = placement.get("asset_id")
        if asset_id:
            placements_by_asset[asset_id].append(placement)

    duplicate_groups = []

    for file_hash, group_assets in sorted(assets_by_hash.items()):
        if len(group_assets) < 2:
            continue

        group_asset_ids = [
            asset.get("asset_id") for asset in group_assets
        ]

        group_placements = []
        for asset_id in group_asset_ids:
            group_placements.extend(
                placements_by_asset.get(asset_id, [])
            )

        documents = sorted({
            p.get("document_id")
            for p in group_placements
            if p.get("document_id")
        })

        subjects = sorted({
            p.get("subject")
            for p in group_placements
            if p.get("subject")
        })

        pages = sorted({
            (p.get("document_id"), p.get("pdf_page_number"))
            for p in group_placements
            if p.get("document_id") and p.get("pdf_page_number") is not None
        })

        if len(documents) > 1:
            scope = "cross_document"
        elif len(documents) == 1:
            scope = "within_one_document"
        else:
            scope = "placement_link_unresolved"

        asset_details = []

        for asset in group_assets:
            asset_id = asset.get("asset_id")
            asset_placements = placements_by_asset.get(asset_id, [])

            asset_details.append({
                "asset_id": asset_id,
                "asset_path": asset.get("asset_path"),
                "relative_asset_path": asset.get("relative_asset_path"),
                "file_size_bytes": asset.get("file_size_bytes"),
                "width": asset.get("width"),
                "height": asset.get("height"),
                "format": asset.get("format"),
                "xref_values": asset.get("xref_values", []),
                "recorded_reference_count": asset.get("reference_count", 0),
                "placement_count": len(asset_placements),
                "placements": [
                    {
                        "document_id": p.get("document_id"),
                        "subject": p.get("subject"),
                        "pdf_page_number": p.get("pdf_page_number"),
                        "xref": p.get("xref"),
                        "placement_index": p.get("placement_index"),
                        "placement": p.get("placement"),
                    }
                    for p in asset_placements
                ],
            })

        duplicate_groups.append({
            "sha256": file_hash,
            "duplicate_file_count": len(group_assets),
            "duplicate_scope": scope,
            "document_ids": documents,
            "subjects": subjects,
            "distinct_document_page_pairs": [
                {
                    "document_id": document_id,
                    "pdf_page_number": page_number,
                }
                for document_id, page_number in pages
            ],
            "total_linked_placements": len(group_placements),
            "asset_details": asset_details,
        })

    report = {
        "audit_version": "1.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_inventory": str(INVENTORY),
        "total_asset_records": len(assets),
        "total_placement_records": len(placements),
        "duplicate_content_groups": len(duplicate_groups),
        "duplicate_asset_files": sum(
            group["duplicate_file_count"]
            for group in duplicate_groups
        ),
        "redundant_files_beyond_one_per_group": sum(
            group["duplicate_file_count"] - 1
            for group in duplicate_groups
        ),
        "groups_within_one_document": sum(
            g["duplicate_scope"] == "within_one_document"
            for g in duplicate_groups
        ),
        "groups_across_documents": sum(
            g["duplicate_scope"] == "cross_document"
            for g in duplicate_groups
        ),
        "groups_with_unresolved_placement_links": sum(
            g["duplicate_scope"] == "placement_link_unresolved"
            for g in duplicate_groups
        ),
        "duplicate_groups": duplicate_groups,
        "important_note": (
            "Identical SHA-256 means identical file bytes. "
            "It does not mean the educational context or page evidence "
            "can be discarded. No files were modified."
        ),
    }

    report_path = INVENTORY / "duplicate_asset_audit.json"

    with report_path.open("w", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)

    csv_path = INVENTORY / "duplicate_asset_audit.csv"

    with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=[
                "sha256",
                "duplicate_scope",
                "asset_id",
                "document_id",
                "subject",
                "pdf_page_number",
                "xref",
                "asset_path",
                "width",
                "height",
                "format",
                "placement_count",
            ],
        )
        writer.writeheader()

        for group in duplicate_groups:
            for asset in group["asset_details"]:
                if not asset["placements"]:
                    writer.writerow({
                        "sha256": group["sha256"],
                        "duplicate_scope": group["duplicate_scope"],
                        "asset_id": asset["asset_id"],
                        "asset_path": asset["asset_path"],
                        "width": asset["width"],
                        "height": asset["height"],
                        "format": asset["format"],
                        "placement_count": 0,
                    })
                    continue

                for placement in asset["placements"]:
                    writer.writerow({
                        "sha256": group["sha256"],
                        "duplicate_scope": group["duplicate_scope"],
                        "asset_id": asset["asset_id"],
                        "document_id": placement["document_id"],
                        "subject": placement["subject"],
                        "pdf_page_number": placement["pdf_page_number"],
                        "xref": placement["xref"],
                        "asset_path": asset["asset_path"],
                        "width": asset["width"],
                        "height": asset["height"],
                        "format": asset["format"],
                        "placement_count": asset["placement_count"],
                    })

    print("\n========== DUPLICATE ASSET AUDIT ==========")
    print(f"Asset records                 : {len(assets)}")
    print(f"Placement records             : {len(placements)}")
    print(f"Duplicate content groups      : {len(duplicate_groups)}")
    print(f"Files in duplicate groups     : {report['duplicate_asset_files']}")
    print(f"Redundant copies              : {report['redundant_files_beyond_one_per_group']}")
    print(f"Within-document groups        : {report['groups_within_one_document']}")
    print(f"Cross-document groups         : {report['groups_across_documents']}")
    print(f"Unresolved placement groups   : {report['groups_with_unresolved_placement_links']}")

    print("\n--- GROUP DETAILS ---")
    for index, group in enumerate(duplicate_groups, start=1):
        print(f"\nGroup {index}")
        print(f"  SHA-256 : {group['sha256']}")
        print(f"  Scope   : {group['duplicate_scope']}")
        print(f"  Subjects: {', '.join(group['subjects']) or 'Unknown'}")
        print(f"  Files   : {group['duplicate_file_count']}")
        print(f"  Linked placements: {group['total_linked_placements']}")

        for asset in group["asset_details"]:
            print(f"    {asset['asset_id']}")
            for placement in asset["placements"]:
                print(
                    f"      {placement['subject']} | "
                    f"PDF page {placement['pdf_page_number']} | "
                    f"XREF {placement['xref']}"
                )

    print("\n--- OUTPUT FILES ---")
    print(report_path)
    print(csv_path)
    print("\nDUPLICATE AUDIT COMPLETE")


if __name__ == "__main__":
    main()
