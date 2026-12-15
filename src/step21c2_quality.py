from __future__ import annotations
import argparse, json, re, hashlib
from collections.abc import Mapping
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

SCHEMA = "step21c-evidence-quality-reconciliation-v2"

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def _page_number(rec: dict, inherited=None):
    loc = rec.get("locator") or {}
    return rec.get("page_number", rec.get("page", loc.get("page_number", inherited)))

def _bbox(rec: dict):
    # Step21C stores OCR geometry under locator.extra.bbox.
    loc = rec.get("locator") or {}
    extra = loc.get("extra") or {}
    return rec.get("bbox", extra.get("bbox"))

def _confidence(rec: dict):
    attrs = rec.get("attributes") or {}
    return rec.get("confidence", attrs.get("confidence"))

def normalize_records(report: dict) -> list[dict]:
    """Normalize the actual Step21C manifest format without mutating it."""
    records = []
    manifest = report.get("manifest") or {}
    pages = manifest.get("pages") or []
    for page in pages:
        inherited_page = page.get("page_number")
        for rec in page.get("evidence") or []:
            if not isinstance(rec, dict):
                continue
            records.append({
                "evidence_id": rec.get("evidence_id"),
                "unit_id": rec.get("unit_id"),
                "page_number": _page_number(rec, inherited_page),
                "text": rec.get("text", ""),
                "bbox": _bbox(rec),
                "confidence": _confidence(rec),
                "language_code": rec.get("language_code"),
                "evidence_type": rec.get("evidence_type"),
                "extraction_method": rec.get("extraction_method"),
                "bbox_coordinate_system": ((rec.get("locator") or {}).get("extra") or {}).get("bbox_coordinate_system"),
                "image_width": ((rec.get("locator") or {}).get("extra") or {}).get("image_width"),
                "image_height": ((rec.get("locator") or {}).get("extra") or {}).get("image_height"),
                "source_locator": rec.get("locator"),
            })
    # Fallback for future report variants where evidence appears in extraction.page_records.
    if not records:
        extraction = report.get("extraction") or {}
        for page in extraction.get("page_records") or []:
            inherited_page = page.get("page_number")
            for rec in page.get("evidence") or page.get("evidence_units") or []:
                if isinstance(rec, dict):
                    records.append({
                        "evidence_id": rec.get("evidence_id"), "unit_id": rec.get("unit_id"),
                        "page_number": _page_number(rec, inherited_page),
                        "text": rec.get("text", ""), "bbox": _bbox(rec),
                        "confidence": _confidence(rec), "language_code": rec.get("language_code"),
                        "evidence_type": rec.get("evidence_type"),
                        "extraction_method": rec.get("extraction_method"),
                        "bbox_coordinate_system": ((rec.get("locator") or {}).get("extra") or {}).get("bbox_coordinate_system"),
                        "image_width": ((rec.get("locator") or {}).get("extra") or {}).get("image_width"),
                        "image_height": ((rec.get("locator") or {}).get("extra") or {}).get("image_height"),
                        "source_locator": rec.get("locator"),
                    })
    return records

def _bbox_values(bbox):
    if isinstance(bbox, Mapping):
        for keys in (("x0","y0","x1","y1"), ("left","top","right","bottom")):
            if all(k in bbox for k in keys):
                return tuple(float(bbox[k]) for k in keys)
    if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
        try: return tuple(float(x) for x in bbox)
        except (TypeError, ValueError): return None
    return None

def bbox_audit(records):
    valid, invalid = [], []
    for i, rec in enumerate(records):
        vals = _bbox_values(rec.get("bbox"))
        if vals is None:
            invalid.append({"record_index": i, "evidence_id": rec.get("evidence_id"), "page_number": rec.get("page_number"), "reason": "BBOX_MISSING_OR_UNRECOGNIZED"})
            continue
        x0,y0,x1,y1 = vals
        reason = None
        if not all(map(lambda x: x == x and abs(x) != float("inf"), vals)):
            reason = "NON_FINITE_COORDINATE"
        elif x1 <= x0 or y1 <= y0:
            reason = "NON_POSITIVE_AREA"
        else:
            w,h = rec.get("image_width"), rec.get("image_height")
            if isinstance(w,(int,float)) and isinstance(h,(int,float)) and (x0 < 0 or y0 < 0 or x1 > w or y1 > h):
                reason = "OUT_OF_PAGE_BOUNDS"
        item = {"record_index": i, "evidence_id": rec.get("evidence_id"), "page_number": rec.get("page_number"), "bbox": list(vals)}
        if reason: item["reason"] = reason; invalid.append(item)
        else: valid.append(item)
    return {"valid_count":len(valid), "invalid_count":len(invalid), "invalid":invalid}

def _iou(a,b):
    ax0,ay0,ax1,ay1=a; bx0,by0,bx1,by1=b
    ix0,iy0,ix1,iy1=max(ax0,bx0),max(ay0,by0),min(ax1,bx1),min(ay1,by1)
    inter=max(0,ix1-ix0)*max(0,iy1-iy0)
    union=max(0,ax1-ax0)*max(0,ay1-ay0)+max(0,bx1-bx0)*max(0,by1-by0)-inter
    return inter/union if union else 0.0

def overlap_audit(records, threshold=0.35):
    pairs=[]
    for i,a in enumerate(records):
        ba=_bbox_values(a.get("bbox"))
        if ba is None: continue
        for j in range(i+1,len(records)):
            b=records[j]
            if str(a.get("page_number")) != str(b.get("page_number")): continue
            bb=_bbox_values(b.get("bbox"))
            if bb is None: continue
            score=_iou(ba,bb)
            if score >= threshold:
                pairs.append({
                    "record_index_a":i,"record_index_b":j,
                    "evidence_id_a":a.get("evidence_id"),"evidence_id_b":b.get("evidence_id"),
                    "page_number":a.get("page_number"),"bbox_iou":round(score,4),
                    "text_a":str(a.get("text",""))[:240],"text_b":str(b.get("text",""))[:240],
                    "disposition":"REVIEW_OVERLAP_DO_NOT_DELETE_EITHER_RECORD"
                })
    return pairs

def language_hint(text):
    devanagari=len(re.findall(r"[\u0900-\u097F]",text))
    latin=len(re.findall(r"[A-Za-z]",text))
    total=devanagari+latin
    label="und" if not total else ("hi_or_other_devanagari" if devanagari/total>=0.25 else ("en_dominant" if latin/total>=0.70 else "mixed_or_uncertain"))
    return {"hint":label,"script_counts":{"devanagari":devanagari,"latin":latin},"confidence":"heuristic_only","replaces_user_supplied_language":False}

class TableParser(HTMLParser):
    def __init__(self):
        super().__init__(); self.tables=[]; self.table=None; self.row=None; self.cell=None
    def handle_starttag(self,tag,attrs):
        tag=tag.lower()
        if tag=="table": self.table=[]
        elif tag=="tr" and self.table is not None: self.row=[]
        elif tag in ("td","th") and self.row is not None: self.cell=[]
    def handle_data(self,data):
        if self.cell is not None: self.cell.append(data)
    def handle_endtag(self,tag):
        tag=tag.lower()
        if tag in ("td","th") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split())); self.cell=None
        elif tag=="tr" and self.row is not None:
            if self.row: self.table.append(self.row)
            self.row=None
        elif tag=="table" and self.table is not None:
            self.tables.append(self.table); self.table=None

def extract_tables(records):
    out=[]
    for idx,rec in enumerate(records):
        txt=rec.get("text","")
        if "<table" not in txt.lower(): continue
        parser=TableParser()
        try: parser.feed(txt)
        except Exception: continue
        for t_idx,rows in enumerate(parser.tables):
            width=max((len(r) for r in rows),default=0)
            rows=[r+[""]*(width-len(r)) for r in rows]
            out.append({"source_record_index":idx,"source_evidence_id":rec.get("evidence_id"),
                "page_number":rec.get("page_number"),"table_index_in_record":t_idx,
                "row_count":len(rows),"column_count":width,"rows":rows,
                "provenance":"DERIVED_FROM_OCR_HTML_TEXT","verification_status":"unverified"})
    return out

def confidence_audit(records,threshold=0.70):
    vals=[]; review=[]
    for i,r in enumerate(records):
        try: c=float(r.get("confidence"))
        except (TypeError,ValueError): continue
        if not 0<=c<=1:
            review.append({"record_index":i,"evidence_id":r.get("evidence_id"),"confidence":c,"reason":"OUT_OF_RANGE"})
        else:
            vals.append(c)
            if c<threshold: review.append({"record_index":i,"evidence_id":r.get("evidence_id"),"page_number":r.get("page_number"),"confidence":c,"reason":"BELOW_REVIEW_THRESHOLD"})
    return {"threshold":threshold,"scored_records":len(vals),"average":round(sum(vals)/len(vals),4) if vals else None,
            "minimum":min(vals) if vals else None,"maximum":max(vals) if vals else None,"review_items":review}

def build_report(source_path,output_path,low_confidence_threshold=0.70,overlap_iou=0.35):
    source_path=Path(source_path); output_path=Path(output_path)
    before=sha256_file(source_path)
    raw=json.loads(source_path.read_text(encoding="utf-8"))
    records=normalize_records(raw)
    by_page={}
    for r in records: by_page.setdefault(str(r.get("page_number","unknown")),[]).append(r)
    page_hints={p:language_hint("\\n".join(str(x.get("text","")) for x in rs)) for p,rs in by_page.items()}
    text="\\n".join(str(r.get("text","")) for r in records)
    report={
      "schema":SCHEMA,"status":"QUALITY_REVIEW_COMPLETE" if records else "FAIL_NO_EVIDENCE_RECORDS_RECOGNIZED",
      "source_report":str(source_path),"source_report_sha256":before,"source_report_unchanged":True,
      "record_count_detected":len(records),"page_count_detected":len(by_page),
      "record_source_path":"manifest.pages[].evidence",
      "language":{"document_hint":language_hint(text),"page_hints":page_hints,
        "source_language_codes":dict(__import__("collections").Counter(str(r.get("language_code")) for r in records)),
        "warning":"Heuristic script hint only; supplied language metadata is not overwritten or treated as verified."},
      "bbox_audit":bbox_audit(records),"overlap_candidates":overlap_audit(records,overlap_iou),
      "confidence_audit":confidence_audit(records,low_confidence_threshold),
      "structured_tables":extract_tables(records),
      "record_index":[{"index":i,"evidence_id":r.get("evidence_id"),"page_number":r.get("page_number"),
          "confidence":r.get("confidence"),"bbox":r.get("bbox"),"language_code":r.get("language_code"),
          "text_preview":str(r.get("text",""))[:180]} for i,r in enumerate(records)],
      "safety":{"postgresql_connected":False,"postgresql_writes":False,"qdrant_connected":False,"qdrant_writes":False,
        "ocr_invoked":False,"source_evidence_modified":False,"source_report_modified":False,
        "evidence_deleted":False,"verification_status_promoted":False}}
    report["source_report_unchanged"]=before==sha256_file(source_path)
    if not report["source_report_unchanged"]: report["status"]="FAIL_SOURCE_REPORT_CHANGED_DURING_AUDIT"
    output_path.parent.mkdir(parents=True,exist_ok=True)
    output_path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    return report

def main():
    ap=argparse.ArgumentParser(description="Step21C.2 read-only evidence QA for Step21C manifest reports")
    ap.add_argument("--input",required=True); ap.add_argument("--output",required=True)
    ap.add_argument("--confidence-threshold",type=float,default=0.70); ap.add_argument("--overlap-iou",type=float,default=0.35)
    a=ap.parse_args()
    r=build_report(a.input,a.output,a.confidence_threshold,a.overlap_iou)
    print(json.dumps({"status":r["status"],"records":r["record_count_detected"],"pages":r["page_count_detected"],
      "overlap_candidates":len(r["overlap_candidates"]),"low_confidence":len(r["confidence_audit"]["review_items"]),
      "tables":len(r["structured_tables"]),"output":a.output,"postgresql_writes":False,"qdrant_writes":False},indent=2))
    if r["status"]!="QUALITY_REVIEW_COMPLETE": raise SystemExit(2)

if __name__=="__main__": main()
