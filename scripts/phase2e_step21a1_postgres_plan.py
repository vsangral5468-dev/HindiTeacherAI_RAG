#!/usr/bin/env python3
"""Step21A.1: read-only correction to Step21A PostgreSQL persistence plan."""
from __future__ import annotations
import argparse, hashlib, json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STEP20A_SCHEMA = "phase2e-step20a-metadata-acceptance-preview-v1"
STEP20B_SCHEMA = "phase2e-step20b-acceptance-reconciliation-v1"
EXPECTED_SHA = "c56e99305305f394954b758ea30c21631fcf68eb5a8c63439f1c9b4c5fa00a2c"
REQUIRED_FIELDS = ("document_type","document_number","document_date","file_number",
                   "issuing_authority","issuing_office","jurisdiction","signatories")

class PlanError(ValueError): pass

def sha256_file(path: Path) -> str:
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()

def load_json(path: Path) -> dict[str,Any]:
    with path.open("r",encoding="utf-8") as f: x=json.load(f)
    if not isinstance(x,dict): raise PlanError(f"{path.name}: root must be an object")
    return x

def verified(metadata, field):
    item=metadata.get(field)
    if not isinstance(item,dict) or item.get("verification_status")!="HUMAN_VERIFIED":
        raise PlanError(f"{field} is not HUMAN_VERIFIED")
    v=item.get("value")
    if v is None or v=="" or v==[]: raise PlanError(f"{field} has no accepted value")
    return item

def build_plan(step9,step20a,step20b,step9_sha=None,step20a_sha=None,step20b_sha=None):
    if step20a.get("schema")!=STEP20A_SCHEMA: raise PlanError("Unexpected Step20A schema")
    if step20b.get("schema")!=STEP20B_SCHEMA: raise PlanError("Unexpected Step20B schema")
    if step20a.get("status")!="PREVIEW_READY_REQUIRES_HUMAN_APPROVAL": raise PlanError("Step20A is not preview-ready")
    if step20b.get("status")!="RECONCILIATION_PASS_WITH_REVIEW_ITEMS": raise PlanError("Step20B reconciliation did not pass")
    if step20b.get("failures")!=[]: raise PlanError("Step20B contains failures")
    if step20b.get("decision")!="NOT_COMMITTED_REQUIRES_EXPLICIT_USER_APPROVAL":
        raise PlanError("Step20B decision is not the expected uncommitted state")
    safety=step20b.get("safety") or {}
    false_flags=("database_connections","database_writes","qdrant_connections","qdrant_writes",
                 "ocr_execution","source_report_modification","metadata_committed")
    if any(safety.get(k) is not False for k in false_flags): raise PlanError("Step20B safety flags do not prove read-only run")
    if safety.get("explicit_approval_required") is not True: raise PlanError("Explicit approval requirement missing")

    accepted=step20a.get("accepted_metadata_preview") or {}
    for f in REQUIRED_FIELDS: verified(accepted,f)
    people=accepted["signatories"]["value"]
    if not isinstance(people,list) or not people: raise PlanError("signatories must be a non-empty list")
    for i,p in enumerate(people,1):
        if not isinstance(p,dict) or p.get("verification_status")!="HUMAN_VERIFIED":
            raise PlanError(f"signatory #{i} is not HUMAN_VERIFIED")
        if not str(p.get("name") or "").strip() or not str(p.get("designation") or "").strip():
            raise PlanError(f"signatory #{i} is missing name or designation")

    source=step20a.get("source_document") or {}
    source_sha=source.get("sha256")
    if source_sha!=EXPECTED_SHA or source.get("source_unchanged") is not True:
        raise PlanError("Step20A source SHA or unchanged flag mismatch")
    records=step9.get("postgres_records") or {}
    docbase=records.get("document") or {}
    if docbase.get("source_sha256")!=source_sha: raise PlanError("Step9 source SHA mismatch")
    if docbase.get("stable_key")!=f"sha256:{source_sha}": raise PlanError("Step9 stable_key mismatch")
    pages=records.get("pages"); evidence=records.get("evidence")
    if not isinstance(pages,list) or len(pages)!=3: raise PlanError("Expected exactly three page records")
    if [p.get("page_number") for p in pages]!=[1,2,3]: raise PlanError("Page records must be 1, 2, 3")
    if not isinstance(evidence,list) or len(evidence)!=19: raise PlanError("Expected exactly 19 evidence records")
    page_numbers={p["page_number"] for p in pages}
    ids=set(); evidence_plan=[]
    for r in evidence:
        eid=r.get("evidence_id"); pn=r.get("page_number")
        if not eid or eid in ids: raise PlanError(f"Missing or duplicate evidence ID: {eid!r}")
        ids.add(eid)
        if pn not in page_numbers: raise PlanError(f"Evidence {eid} references unknown page {pn}")
        if r.get("verification_status")!="unverified": raise PlanError(f"Unexpected verification status: {eid}")
        bbox=r.get("bbox")
        if bbox is None:
            bbox=(((r.get("provenance") or {}).get("locator") or {}).get("extra") or {}).get("bbox")
        evidence_plan.append({
            **r,
            # Both NOT NULL document_id and optional page_id must be resolved
            # inside the future persistence transaction using returned IDs.
            "document_id":"RESOLVE_FROM_UPSERTED_DOCUMENT",
            "page_id":None,
            "bbox":bbox,
            "page_id_resolution":"RESOLVE_FROM_INSERTED_DOCUMENT_PAGE_BY_PAGE_NUMBER",
            "verification_status":"unverified",
        })

    dispositions={d.get("evidence_id"):d for d in step20a.get("evidence_dispositions",[])}
    if len(dispositions)!=4 or not set(dispositions).issubset(ids):
        raise PlanError("Four adjudicated evidence dispositions must map to Step9 evidence IDs")
    unresolved=step20b.get("unresolved_candidates")
    if not isinstance(unresolved,list) or len(unresolved)!=9:
        raise PlanError("All nine unresolved candidates must be retained")
    if any(x.get("disposition")!="REMAINS_REVIEW_REQUIRED" for x in unresolved):
        raise PlanError("An unresolved candidate is not review-required")

    dtype=accepted["document_type"]["value"]; docno=accepted["document_number"]["value"]
    date=accepted["document_date"]["normalized_iso_date"]; date_text=accepted["document_date"]["value"]
    fileno=accepted["file_number"]["value"]; authority=accepted["issuing_authority"]["value"]
    office=accepted["issuing_office"]["value"]; jurisdiction=accepted["jurisdiction"]["value"]
    if dtype!="circular" or date!="2026-12-01": raise PlanError("Document type/date differ from approved values")

    document=dict(docbase)
    document.update({"document_type":dtype,"issuing_office":office,"subject":None,
                     "issuing_org_id":None,"jurisdiction_id":None,
                     "search_text":"\n\n".join((p.get("extracted_text") or p.get("native_text") or "") for p in pages).strip()})
    metadata=dict(document.get("metadata") or {})
    metadata["human_verified_acceptance"]={
        "document_number":docno,"document_date":date_text,"document_date_iso":date,
        "file_number":fileno,"issuing_authority":authority,"issuing_office":office,
        "jurisdiction":jurisdiction,"signatories":people,"verification_status":"HUMAN_VERIFIED",
        "step20a_sha256":step20a_sha,"step20b_sha256":step20b_sha}
    metadata["review_controls"]={
        "unresolved_candidate_count":9,"unresolved_candidates":unresolved,"subject_excluded":True,
        "prior_document_reference_excluded_as_current_identifier":True,
        "organization_registry_resolution_required":True,"jurisdiction_registry_resolution_required":True,
        "signatory_evidence_linkage_unresolved":True}
    document["metadata"]=metadata

    page_rows=[{"document_id":"RESOLVE_FROM_UPSERTED_DOCUMENT","page_number":p["page_number"],
        "page_label":p.get("page_label"),"native_text":p.get("native_text"),
        "extracted_text":p.get("extracted_text"),"text_language":p.get("text_language","und"),
        "extraction_method":p.get("extraction_method","unknown"),"page_sha256":p.get("page_sha256"),
        "page_metadata":p.get("page_metadata") or {}} for p in pages]

    primary=next((eid for eid,d in dispositions.items()
                  if d.get("role")=="PRIMARY_COMPOSITE_CIRCULAR_NUMBER_AND_DATE_SUPPORT"),None)
    file_ev=next((eid for eid,d in dispositions.items() if d.get("role")=="FILE_NUMBER"),None)
    identifiers=[
        {"document_id":"RESOLVE_FROM_UPSERTED_DOCUMENT","identifier_type":"circular_number",
         "identifier_value":docno,"normalized_value":docno,"issuing_authority":authority,"evidence_id":primary},
        {"document_id":"RESOLVE_FROM_UPSERTED_DOCUMENT","identifier_type":"file_number",
         "identifier_value":fileno,"normalized_value":fileno,"issuing_authority":authority,"evidence_id":file_ev}]
    dates=[{"document_id":"RESOLVE_FROM_UPSERTED_DOCUMENT","date_type":"issue_date","date_value":date,
            "date_text":date_text,"calendar_system":"gregorian","evidence_id":primary,"confidence":None}]
    parties=[{"document_id":"RESOLVE_FROM_UPSERTED_DOCUMENT","person_name":p["name"],"role":"signatory",
              "designation":p["designation"],"organization_id":None,"jurisdiction_id":None,"evidence_id":None,
              "party_metadata":{"verification_status":"HUMAN_VERIFIED","basis":p.get("basis"),
                                "evidence_linkage":"NOT_ASSIGNED_IN_STEP18; DO_NOT_INFER"}} for p in people]

    return {
      "schema":"phase2e-step21a-postgres-persistence-plan-v1",
      "revision":"21A.1",
      "generated_at_utc":datetime.now(timezone.utc).isoformat(),
      "status":"PLAN_READY_REQUIRES_SCHEMA_PREFLIGHT_AND_EXPLICIT_APPROVAL",
      "decision":"NO_DATABASE_WRITE_AUTHORIZED",
      "source_document":{"filename":source.get("filename"),"sha256":source_sha,"stable_key":docbase["stable_key"]},
      "target_tables":{
        "htdoc.documents":{"operation":"UPSERT_BY_stable_key","row":document},
        "htdoc.document_pages":{"operation":"UPSERT_BY_document_id_page_number","rows":page_rows},
        "htdoc.evidence_records":{"operation":"UPSERT_BY_evidence_id","rows":evidence_plan,
          "required_fk_resolution":{"document_id":"UPSERTED_DOCUMENT.document_id",
            "page_id":"INSERTED_PAGE.page_id_LOOKUP_BY_document_id_AND_page_number"},
          "verification_policy":"Keep OCR evidence unverified; human-verified metadata does not verify OCR records."},
        "htdoc.document_identifiers":{"operation":"UPSERT_BY_identifier_type_normalized_value_document_id","rows":identifiers},
        "htdoc.document_dates":{"operation":"INSERT_OR_RECONCILE_ISSUE_DATE","rows":dates},
        "htdoc.document_parties":{"operation":"INSERT_SIGNATORIES_WITHOUT_UNSUPPORTED_EVIDENCE_LINKS","rows":parties}},
      "deferred_resolution":[
        {"field":"issuing_authority","value":authority,"target":"htdoc.organizations",
         "action":"LOOKUP_EXISTING_CANONICAL_ORGANIZATION; do not create automatically","foreign_key":"issuing_org_id"},
        {"field":"jurisdiction","value":jurisdiction,"target":"htdoc.jurisdictions",
         "action":"LOOKUP_EXISTING_CANONICAL_JURISDICTION; do not create automatically","foreign_key":"jurisdiction_id"},
        {"field":"signatory_evidence","value":[p["name"] for p in people],"target":"htdoc.evidence_records",
         "action":"NO_DIRECT_EVIDENCE_ID_ASSIGNED; do not infer"},
        {"field":"prior_document_reference","value":"1311-GAD of 2001","target":"htdoc.document_relationships",
         "action":"DEFER until target document identity is independently resolved"}],
      "indexing_outbox":{"planned":True,"operation":"upsert","entity_type":"document",
        "entity_key":docbase["stable_key"],"write_now":False,
        "note":"Enqueue in the same future approved PostgreSQL transaction; no Qdrant operation now."},
      "counts":{"document_rows":1,"page_rows":len(page_rows),"evidence_rows":len(evidence_plan),
        "identifier_rows":len(identifiers),"date_rows":len(dates),"signatory_rows":len(parties),
        "unresolved_candidates":len(unresolved),"adjudicated_evidence_dispositions":len(dispositions)},
      "review_gates":[
        "Run live read-only schema and duplicate-row preflight; historical schema snapshot is not current-state proof.",
        "Resolve issuing organization and jurisdiction against existing canonical registry rows.",
        "Check stable_key/source_sha256 for an existing document and stop on conflicting content.",
        "Resolve document_id and page_id for every evidence row inside the same future transaction.",
        "Confirm Step11 corrected bbox mapping before persistence; only Step9-provided bbox is included here.",
        "Keep OCR evidence verification_status=unverified.",
        "Keep subject excluded and all nine unresolved candidates review-required.",
        "Do not create a relationship to the 2001 order until target identity is independently resolved.",
        "Execute persistence and outbox enqueue atomically with rollback verification."],
      "lineage":{"step9_report_sha256":step9_sha,"step20a_report_sha256":step20a_sha,"step20b_report_sha256":step20b_sha},
      "safety":{"database_connections":False,"database_writes":False,"qdrant_connections":False,
        "qdrant_writes":False,"ocr_execution":False,"source_report_modification":False,
        "metadata_committed":False,"explicit_approval_required":True}}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--step9",required=True); ap.add_argument("--step20a",required=True)
    ap.add_argument("--step20b",required=True); ap.add_argument("--output",required=True)
    a=ap.parse_args(); p9,p20a,p20b,out=map(Path,(a.step9,a.step20a,a.step20b,a.output))
    plan=build_plan(load_json(p9),load_json(p20a),load_json(p20b),sha256_file(p9),sha256_file(p20a),sha256_file(p20b))
    out.parent.mkdir(parents=True,exist_ok=True); tmp=out.with_suffix(out.suffix+".tmp")
    with tmp.open("w",encoding="utf-8",newline="\n") as f: json.dump(plan,f,ensure_ascii=False,indent=2); f.write("\n")
    tmp.replace(out)
    print("STATUS:",plan["status"]); print("REVISION:",plan["revision"])
    print("COUNTS:",json.dumps(plan["counts"],sort_keys=True))
    print("SAFETY: database_writes=False, qdrant_writes=False"); print("OUTPUT:",out)
    return 0
if __name__=="__main__": raise SystemExit(main())
