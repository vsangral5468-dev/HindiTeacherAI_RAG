from src.step21c3_reconcile import reconcile
def fixture():
 ids=[("011df680-d000-5bce-9495-d7d5cf585a2c",1,.617),("0e5c8fa7-d0c9-56f7-b657-1e24869686c6",1,.574),
 ("b3201104-43b0-5d03-a1b4-568aaa49ddd3",2,.648),("c5696761-99df-550d-a236-c436813a21e8",2,.745)]
 rec=[{"evidence_id":i,"page_number":p,"confidence":c} for i,p,c in ids]
 rec += [{"evidence_id":f"x{i}","page_number":(i%3)+1} for i in range(15)]
 return {"schema":"step21c-evidence-quality-reconciliation-v2","status":"QUALITY_REVIEW_COMPLETE",
 "record_count_detected":19,"page_count_detected":3,"record_index":rec,
 "structured_tables":[{"source_evidence_id":"x0","page_number":1},{"source_evidence_id":"x1","page_number":2}],
 "language":{"source_language_codes":{"hi":19},"document_hint":{"hint":"en_dominant"}},
 "bbox_audit":{"valid_count":19,"invalid_count":0},"confidence_audit":{"average":.77,"review_items":[{}]*8},
 "overlap_candidates":[],"safety":{k:False for k in ("postgresql_connected","postgresql_writes","qdrant_connected","qdrant_writes","ocr_invoked","source_evidence_modified","source_report_modified","evidence_deleted","verification_status_promoted")}}
def test_four_human_dispositions_match():
 r=reconcile(fixture()); assert r["human_adjudication"]["matched"]==4
def test_unresolved_nine_stay_open():
 r=reconcile(fixture()); assert r["unresolved_candidates"]["count"]==9 and r["decision"]=="NOT_READY_FOR_POSTGRESQL_COMMIT"
def test_language_conflict_not_overwritten():
 r=reconcile(fixture()); assert r["language_reconciliation"]["status"]=="REVIEW_REQUIRED_SOURCE_METADATA_CONFLICT"
def test_missing_id_fails():
 q=fixture(); q["record_index"]=[x for x in q["record_index"] if x["evidence_id"]!="c5696761-99df-550d-a236-c436813a21e8"]
 assert reconcile(q)["status"]=="RECONCILIATION_FAIL"
def test_side_effects_false():
 r=reconcile(fixture()); assert r["safety"]["postgresql_writes"] is False and r["safety"]["qdrant_writes"] is False
