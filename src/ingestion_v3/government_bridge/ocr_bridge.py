from __future__ import annotations
import gc, hashlib, json, os, sys, tempfile, time
from pathlib import Path
from typing import Any, Callable
from src.ingestion_v3.contracts import EvidenceUnit, ParsedDocument, SourceLocator
from .adapter_bridge import build_manifest_from_parsed
from .postgres_mapping import manifest_to_postgres_records

EXTRACTION_METHOD = "bodhan_indicocr_ocr_cpu"
NATIVE_EXTRACTION_METHOD = "pymupdf_native_text"

class OCRBridgeError(RuntimeError):
    pass

def _file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def _unit_id(source_hash: str, page: int, order: int, text: str,
             *, prefix: str = "ocr") -> str:
    th = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return prefix + ":" + hashlib.sha256(
        f"{source_hash}|{page}|{order}|{th}".encode()
    ).hexdigest()

def _default_engine(model: Path):
    sys.path.insert(0, str(model))
    from indic_ocr import IndicOCR
    return IndicOCR.from_pretrained(path=model, device="cpu")

def _image_coverage(page) -> float:
    """Approximate the fraction of a PDF page covered by embedded raster images."""
    try:
        rect = page.rect
        page_area = float(rect.width) * float(rect.height)
        if page_area <= 0:
            return 0.0
        infos = page.get_image_info(xrefs=True)
    except (AttributeError, TypeError, ValueError):
        return 0.0
    area = 0.0
    for info in infos or []:
        bbox = info.get("bbox") if isinstance(info, dict) else None
        if bbox is None:
            continue
        try:
            x0, y0, x1, y1 = [float(v) for v in bbox]
            area += max(0.0, x1 - x0) * max(0.0, y1 - y0)
        except (TypeError, ValueError):
            continue
    return min(1.0, area / page_area)


def _close(engine):
    """Use Bodhan's close() when available; otherwise release via Python GC.

    Some supported IndicOCR builds do not expose a public close() method.
    Absence of that optional method must not invalidate OCR results.
    """
    close = getattr(engine, "close", None)
    if callable(close):
        close()
        return True
    return False

def build_ocr_dry_run(source_path, model_path, *, dpi=150, language_code="und",
                      document_type="unknown", title=None, metadata=None,
                      engine_factory: Callable | None=None) -> dict[str, Any]:
    import pymupdf
    source, model = Path(source_path).resolve(), Path(model_path).resolve()
    if not source.is_file(): raise OCRBridgeError(f"PDF not found: {source}")
    if not model.is_dir(): raise OCRBridgeError(f"Model directory not found: {model}")
    if not 72 <= dpi <= 300: raise OCRBridgeError("dpi must be between 72 and 300")
    before, size, started = _file_hash(source), source.stat().st_size, time.time()
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    engine = None
    units, page_reports = [], []
    native_count = ocr_count = 0
    factory = engine_factory or _default_engine
    try:
        with pymupdf.open(source) as pdf:
            if len(pdf) < 1: raise OCRBridgeError("PDF has no pages")
            for i, page in enumerate(pdf):
                pn = i + 1
                native = (page.get_text("text") or "").strip()
                if native:
                    native_count += 1
                    units.append(EvidenceUnit(
                        unit_id=_unit_id(before, pn, 0, native, prefix="native"),
                        text=native,
                        locator=SourceLocator(
                            kind="pdf_native_text",
                            page_number=pn,
                            page_label=str(pn),
                        ),
                        extraction_method=NATIVE_EXTRACTION_METHOD,
                        language_code=language_code or "und",
                        attributes={
                            "extractor": "PyMuPDF",
                            "native_text_character_count": len(native),
                        },
                    ))

                image_coverage = _image_coverage(page)
                # A page may contain selectable headings plus a scanned image.
                # Preserve native text and OCR the page when raster coverage
                # is significant, rather than skipping OCR on any native text.
                should_ocr = not native or image_coverage >= 0.12
                if not should_ocr:
                    page_reports.append({
                        "page_number": pn,
                        "status": "NATIVE_TEXT_PRESENT_OCR_SKIPPED",
                        "native_text_chars": len(native),
                        "image_coverage": round(image_coverage, 4),
                        "ocr_reason": "native_text_page_without_significant_raster_image",
                        "evidence_units": 1,
                    })
                    continue
                ocr_count += 1
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                    image_path = Path(tmp.name)
                try:
                    pix.save(str(image_path))
                    if engine is None: engine = factory(model)
                    parsed = engine.parse(str(image_path))
                    blocks = parsed.get("blocks", []) if isinstance(parsed, dict) else None
                    if not isinstance(blocks, list):
                        raise OCRBridgeError(f"Page {pn}: malformed OCR blocks")
                    count, chars = 0, 0
                    for pos, block in enumerate(blocks):
                        if not isinstance(block, dict): raise OCRBridgeError(f"Page {pn}: invalid block")
                        text = block.get("text")
                        if not isinstance(text, str) or not text.strip(): continue
                        order = block.get("order", pos)
                        if isinstance(order, bool) or not isinstance(order, int):
                            raise OCRBridgeError(f"Page {pn}: invalid block order")
                        bbox = block.get("bbox_xyxy")
                        if bbox is not None:
                            if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                                raise OCRBridgeError(f"Page {pn}: invalid bbox")
                            try: bbox = [float(v) for v in bbox]
                            except (TypeError, ValueError): raise OCRBridgeError(f"Page {pn}: invalid bbox values")
                        conf = block.get("conf")
                        try: conf = float(conf) if conf is not None else None
                        except (TypeError, ValueError): conf = None
                        label = str(block.get("label") or "Text")
                        units.append(EvidenceUnit(
                            unit_id=_unit_id(before, pn, order, text.strip()),
                            text=text.strip(),
                            locator=SourceLocator(kind="pdf_ocr_block", page_number=pn,
                                page_label=str(pn), extra={"bbox": bbox,
                                "bbox_coordinate_system": "rendered_page_pixels",
                                "image_width": pix.width, "image_height": pix.height,
                                "block_order": order, "block_label": label}),
                            extraction_method=EXTRACTION_METHOD,
                            language_code=language_code or "und",
                            attributes={"ocr_engine": "Bodhan IndicOCR", "device": "cpu",
                                "model_path": str(model), "dpi": dpi, "block_order": order,
                                "block_label": label, "confidence": conf}))
                        count += 1
                        chars += len(text.strip())
                    if native and count:
                        page_status = "NATIVE_TEXT_AND_IMAGE_OCR_COMPLETED"
                    elif native:
                        page_status = "NATIVE_TEXT_AND_IMAGE_OCR_NO_TEXT_REVIEW_REQUIRED"
                    else:
                        page_status = "OCR_COMPLETED" if count else "OCR_NO_TEXT_REVIEW_REQUIRED"
                    page_reports.append({"page_number": pn,
                        "status": page_status,
                        "native_text_chars": len(native),
                        "image_coverage": round(image_coverage, 4),
                        "ocr_reason": "no_native_text" if not native else "significant_raster_image",
                        "ocr_blocks": len(blocks),
                        "evidence_units": count, "ocr_text_chars": chars})
                finally:
                    image_path.unlink(missing_ok=True)
    finally:
        if engine is not None:
            try:
                _close(engine)
            finally:
                # Drop the final bridge reference and collect model wrappers
                # when the installed IndicOCR build has no public close().
                engine = None
                gc.collect()

    after = _file_hash(source)
    if before != after or source.stat().st_size != size:
        raise OCRBridgeError("Source PDF changed during OCR")
    manifest = records = None
    status = "REVIEW_REQUIRED"
    if units:
        parsed_doc = ParsedDocument(
            schema_version="ingestion-v3", source_path=str(source),
            source_filename=source.name, source_sha256=before,
            mime_type="application/pdf", format="pdf", units=tuple(units),
            metadata={"page_count": len(page_reports),
                "extraction_policy": "extract native text from every text-bearing page; additionally OCR pages with no native text or significant embedded raster-image coverage (>=12% of page area)",
                "ocr_engine": "Bodhan IndicOCR", "ocr_device": "cpu", "ocr_dpi": dpi})
        manifest = build_manifest_from_parsed(parsed_doc, title=title,
            document_type=document_type, language_code=language_code, metadata=metadata)
        records = manifest_to_postgres_records(manifest)
        status = "PASS"
    return {"status": status, "source": {"path": str(source), "sha256": before,
        "sha256_after": after, "size_bytes": size, "unchanged": before == after},
        "model": {"name": "Bodhan IndicOCR", "path": str(model), "device": "cpu", "dpi": dpi},
        "timing_seconds": round(time.time()-started, 3), "page_count": len(page_reports),
        "pages_native_text_extracted": native_count,
        "pages_native_text_ocr_skipped": native_count,
        "pages_native_text_skipped": native_count,  # backward-compatible: OCR was skipped, not text extraction
        "pages_ocr_attempted": ocr_count,
        "evidence_unit_count": len(units), "pages": page_reports,
        "manifest": manifest, "postgres_records": records,
        "persistence": {"postgresql_written": False, "qdrant_written": False,
                        "source_modified": False}}

def write_json_report(result, output_path):
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_suffix(dest.suffix + ".tmp")
    temp.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    os.replace(temp, dest)
    return dest
