import json
from pathlib import Path
from src.step21c2_quality import normalize_records, build_report, language_hint, overlap_audit

def test_language_is_only_a_hint():
    x=language_hint("Government of Jammu and Kashmir")
    assert x["hint"]=="en_dominant" and x["confidence"]=="heuristic_only"

def test_actual_step21c_manifest_shape():
    raw={"manifest":{"pages":[{"page_number":1,"evidence":[
        {"evidence_id":"e1","text":"Circular","language_code":"hi","attributes":{"confidence":0.55},
         "locator":{"page_number":1,"extra":{"bbox":[1,2,40,20],"image_width":100,"image_height":100}}},
        {"evidence_id":"e2","text":"Text","attributes":{"confidence":0.9},
         "locator":{"page_number":1,"extra":{"bbox":[1,2,40,20],"image_width":100,"image_height":100}}}
    ]}]}}
    records=normalize_records(raw)
    assert len(records)==2
    assert records[0]["page_number"]==1
    assert records[0]["confidence"]==0.55
    assert records[0]["bbox"]==[1,2,40,20]
    assert len(overlap_audit(records))==1

def test_real_uploaded_report_detects_19_records():
    p=Path("/mnt/data/step21c_ocr_dry_run_report.json")
    if not p.exists(): return
    raw=json.loads(p.read_text(encoding="utf-8"))
    records=normalize_records(raw)
    assert len(records)==19
    assert len({r["page_number"] for r in records})==3
    assert all(r["bbox"] is not None for r in records)
    assert all(r["confidence"] is not None for r in records)

def test_full_report_is_read_only(tmp_path):
    source=tmp_path/"in.json"; out=tmp_path/"out.json"
    source.write_text(json.dumps({"manifest":{"pages":[{"page_number":1,"evidence":[
      {"evidence_id":"e1","text":"<table><tr><td>A</td><td>B</td></tr></table>",
       "attributes":{"confidence":0.95},"locator":{"page_number":1,"extra":{"bbox":[0,0,20,20],"image_width":50,"image_height":50}}}
    ]}]}}),encoding="utf-8")
    before=source.read_bytes()
    r=build_report(source,out)
    assert source.read_bytes()==before
    assert r["record_count_detected"]==1
    assert r["structured_tables"][0]["rows"]==[["A","B"]]
    assert r["safety"]["postgresql_writes"] is False
    assert r["safety"]["verification_status_promoted"] is False
