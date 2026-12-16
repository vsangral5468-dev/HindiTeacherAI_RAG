import argparse, hashlib, json
from pathlib import Path
SCHEMA="step21c-evidence-reconciliation-v1"
HUMAN=[
("011df680-d000-5bce-9495-d7d5cf585a2c",1,"PRIMARY_COMPOSITE_CIRCULAR_NUMBER_AND_DATE_EVIDENCE","Primary composite circular heading/date evidence."),
("0e5c8fa7-d0c9-56f7-b657-1e24869686c6",1,"OVERLAPPING_DUPLICATE_DATE_SEGMENTATION","Preserve ID; not a second printed date."),
("b3201104-43b0-5d03-a1b4-568aaa49ddd3",2,"REPEATED_DATE_ON_PAGE_2","Distinct repeated date occurrence on page 2."),
("c5696761-99df-550d-a236-c436813a21e8",2,"FILE_NUMBER_EVIDENCE","GAD-SERV0KAS/43/2021; character is numeric zero.")
]
UNRESOLVED_COUNT=9
def sha(p):
 h=hashlib.sha256()
 with Path(p).open("rb") as f:
  for b in iter(lambda:f.read(1048576),b""): h.update(b)
 return h.hexdigest()
def reconcile(q):
 records=q.get("record_index",[])
 byid={r.get("evidence_id"):r for r in records if r.get("evidence_id")}
 ds=[]; missing=[]; mismatch=[]
 for eid,page,decision,note in HUMAN:
  r=byid.get(eid)
  if not r:
   missing.append(eid); ds.append({"evidence_id":eid,"expected_page":page,"decision":decision,"reconciliation_status":"MISSING_FROM_QUALITY_REPORT"}); continue
  actual=r.get("page_number")
  if actual!=page: mismatch.append({"evidence_id":eid,"expected_page":page,"actual_page":actual})
  ds.append({"evidence_id":eid,"expected_page":page,"actual_page":actual,"decision":decision,"note":note,
             "confidence":r.get("confidence"),"reconciliation_status":"MATCHED" if actual==page else "PAGE_MISMATCH"})
 tables=[]
 for t in q.get("structured_tables",[]):
  r=byid.get(t.get("source_evidence_id"))
  tables.append({"source_evidence_id":t.get("source_evidence_id"),"page_number":t.get("page_number"),
    "source_record_present":r is not None,"page_matches_source":bool(r and r.get("page_number")==t.get("page_number")),
    "rows":t.get("rows",[]),"row_count":t.get("row_count"),"column_count":t.get("column_count"),
    "provenance":t.get("provenance"),"verification_status":t.get("verification_status")})
 fails=[]
 if q.get("status")!="QUALITY_REVIEW_COMPLETE": fails.append("QUALITY_REPORT_NOT_COMPLETE")
 if len(records)!=19 or q.get("record_count_detected")!=19: fails.append("EXPECTED_19_EVIDENCE_RECORDS")
 if q.get("page_count_detected")!=3: fails.append("EXPECTED_3_PAGES")
 if missing: fails.append("HUMAN_ADJUDICATED_EVIDENCE_MISSING")
 if mismatch: fails.append("HUMAN_ADJUDICATED_PAGE_MISMATCH")
 if len(tables)!=2 or any(not t["source_record_present"] or not t["page_matches_source"] for t in tables): fails.append("TABLE_PROVENANCE_MISMATCH")
 safety=q.get("safety",{})
 safety_keys=("postgresql_connected","postgresql_writes","qdrant_connected","qdrant_writes","ocr_invoked","source_evidence_modified","source_report_modified","evidence_deleted","verification_status_promoted")
 if any(safety.get(k) is not False for k in safety_keys): fails.append("UNEXPECTED_SIDE_EFFECT_FLAG")
 lang=q.get("language",{})
 return {
  "schema":SCHEMA,"status":"RECONCILIATION_PASS_WITH_REVIEW_ITEMS" if not fails else "RECONCILIATION_FAIL",
  "quality_report_schema":q.get("schema"),"quality_report_source_sha256":q.get("source_report_sha256"),
  "evidence_record_count":len(records),"page_count":q.get("page_count_detected"),
  "human_adjudication":{"expected":4,"matched":sum(x["reconciliation_status"]=="MATCHED" for x in ds),
    "missing_ids":missing,"page_mismatches":mismatch,"dispositions":ds},
  "unresolved_candidates":{"count":UNRESOLVED_COUNT,"status":"REMAINS_REVIEW_REQUIRED",
    "source":"Corrected Step17B investigation summary","candidate_ids_included":False,
    "note":"Candidate-level Step17B report was not included with this upload; IDs are not fabricated."},
  "tables":{"count":len(tables),"checks":tables,"all_provenance_links_valid":len(tables)==2 and all(t["source_record_present"] and t["page_matches_source"] for t in tables)},
  "language_reconciliation":{"source_language_codes":lang.get("source_language_codes",{}),
    "script_hint":lang.get("document_hint",{}),"status":"REVIEW_REQUIRED_SOURCE_METADATA_CONFLICT",
    "action":"Preserve supplied hi codes; do not overwrite based on heuristic English-dominant hint."},
  "quality_summary":{"bbox_valid":q.get("bbox_audit",{}).get("valid_count"),"bbox_invalid":q.get("bbox_audit",{}).get("invalid_count"),
    "confidence_average":q.get("confidence_audit",{}).get("average"),
    "low_confidence_count":len(q.get("confidence_audit",{}).get("review_items",[])),
    "geometric_overlap_candidates":len(q.get("overlap_candidates",[]))},
  "review_items":[
   "Nine unresolved Step17B candidates remain review-required; IDs not fabricated.",
   "Eight OCR records below 0.70 remain unverified.",
   "Language codes hi conflict with English-dominant script heuristic; human confirmation required.",
   "Zero geometric overlaps at IoU >= 0.35 does not supersede human-adjudicated text overlap decisions.",
   "Both OCR-derived tables remain unverified; check cell values against source pages."
  ],
  "fail_reasons":fails,"decision":"NOT_READY_FOR_POSTGRESQL_COMMIT",
  "safety":{"postgresql_connected":False,"postgresql_writes":False,"qdrant_connected":False,"qdrant_writes":False,
   "ocr_invoked":False,"source_quality_report_modified":False,"evidence_modified":False,"evidence_deleted":False,
   "verification_status_promoted":False,"explicit_user_approval_for_future_commit_required":True}
 }
def main():
 ap=argparse.ArgumentParser()
 ap.add_argument("--input",required=True); ap.add_argument("--output",required=True); a=ap.parse_args()
 before=sha(a.input); q=json.loads(Path(a.input).read_text(encoding="utf-8")); r=reconcile(q)
 r["input_quality_file_sha256"]=before
 if sha(a.input)!=before: r["status"]="RECONCILIATION_FAIL"; r["fail_reasons"].append("INPUT_CHANGED_DURING_RUN")
 out=Path(a.output); out.parent.mkdir(parents=True,exist_ok=True); out.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding="utf-8")
 print(json.dumps({"status":r["status"],"human_dispositions_matched":r["human_adjudication"]["matched"],
  "human_dispositions_expected":4,"unresolved_candidates":9,"tables":r["tables"]["count"],
  "decision":r["decision"],"postgresql_writes":False,"qdrant_writes":False,"output":a.output},indent=2))
 if r["status"]!="RECONCILIATION_PASS_WITH_REVIEW_ITEMS": raise SystemExit(2)
if __name__=="__main__": main()
