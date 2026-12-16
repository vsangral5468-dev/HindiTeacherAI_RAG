
from __future__ import annotations
import hashlib, json, uuid
from typing import Any

EXPECTED_SHA = "c56e99305305f394954b758ea30c21631fcf68eb5a8c63439f1c9b4c5fa00a2c"
PLAN_SCHEMA = "phase2e-step21a-postgres-persistence-plan-v1"

DOC_COLS = (
    "stable_key","title","title_local","document_type","language_code","language_codes",
    "issuing_org_id","jurisdiction_id","issuing_office","subject","abstract_text",
    "source_uri","source_filename","source_sha256","mime_type","page_count",
    "publication_status","effective_status","metadata","search_text"
)
PAGE_COLS = (
    "page_number","page_label","native_text","extracted_text","text_language",
    "extraction_method","page_sha256","page_metadata"
)
EV_COLS = (
    "evidence_id","evidence_type","field_path","evidence_text","page_number","bbox",
    "source_model","confidence","verification_status","provenance"
)

def validate_plan(p: dict[str, Any]) -> None:
    if p.get("schema") != PLAN_SCHEMA or p.get("revision") != "21A.1":
        raise ValueError("Unsupported plan schema/revision")
    if p.get("decision") != "NO_DATABASE_WRITE_AUTHORIZED":
        raise ValueError("Plan is not the expected no-write plan")
    src = p.get("source_document") or {}
    if src.get("sha256") != EXPECTED_SHA or src.get("stable_key") != "sha256:"+EXPECTED_SHA:
        raise ValueError("Source identity mismatch")
    if (p.get("safety") or {}).get("metadata_committed") is not False:
        raise ValueError("Plan metadata_committed must be false")
    t = p.get("target_tables") or {}
    needed = {"htdoc.documents","htdoc.document_pages","htdoc.evidence_records",
              "htdoc.document_identifiers","htdoc.document_dates","htdoc.document_parties"}
    if not needed.issubset(t):
        raise ValueError("Required target table missing")
    expected = {"document_rows":1,"page_rows":3,"evidence_rows":19,
                "identifier_rows":2,"date_rows":1,"signatory_rows":2,
                "unresolved_candidates":9}
    for k,v in expected.items():
        if (p.get("counts") or {}).get(k) != v:
            raise ValueError(f"Unexpected {k}")
    d = t["htdoc.documents"]["row"]
    if d.get("subject") is not None or d.get("issuing_org_id") is not None or d.get("jurisdiction_id") is not None:
        raise ValueError("Subject or unreviewed registry IDs were promoted")
    pages = t["htdoc.document_pages"]["rows"]
    if [x.get("page_number") for x in pages] != [1,2,3]:
        raise ValueError("Expected pages 1,2,3")
    ev = t["htdoc.evidence_records"]["rows"]
    if len(ev) != 19:
        raise ValueError("Expected 19 evidence rows")
    ids=set()
    for x in ev:
        if x.get("document_id") != "RESOLVE_FROM_UPSERTED_DOCUMENT":
            raise ValueError("Evidence document FK placeholder missing")
        if x.get("page_id_resolution") != "RESOLVE_FROM_INSERTED_DOCUMENT_PAGE_BY_PAGE_NUMBER":
            raise ValueError("Evidence page FK resolution missing")
        if x.get("verification_status") != "unverified":
            raise ValueError("OCR evidence must remain unverified")
        if x.get("page_number") not in (1,2,3):
            raise ValueError("Invalid evidence page number")
        if not x.get("evidence_id") or x["evidence_id"] in ids:
            raise ValueError("Missing/duplicate evidence_id")
        ids.add(x["evidence_id"])
    if len(t["htdoc.document_identifiers"]["rows"]) != 2 or len(t["htdoc.document_dates"]["rows"]) != 1 or len(t["htdoc.document_parties"]["rows"]) != 2:
        raise ValueError("Metadata row counts do not match approved plan")
    if p.get("indexing_outbox",{}).get("entity_key") != src["stable_key"]:
        raise ValueError("Outbox event key mismatch")

def _jsonb(value):
    from psycopg.types.json import Jsonb
    if value is None: value = {}
    if not isinstance(value,(dict,list)):
        raise TypeError("JSONB accepts dict/list only")
    return Jsonb(value)

def _lock(conn, key: str):
    raw=hashlib.sha256(key.encode("utf-8")).digest()[:8]
    lock_id=int.from_bytes(raw,"big",signed=True)
    conn.execute("SELECT pg_advisory_xact_lock(%s)",(lock_id,))

def _registry_ids(conn, doc):
    accepted=(doc.get("metadata") or {}).get("human_verified_acceptance") or {}
    org=None; jur=None
    authority=accepted.get("issuing_authority")
    jurisdiction=accepted.get("jurisdiction")
    if authority:
        rows=conn.execute(
            "SELECT organization_id FROM htdoc.organizations WHERE lower(btrim(official_name))=lower(btrim(%s))",
            (authority,)).fetchall()
        if len(rows)>1: raise RuntimeError("Ambiguous exact organization registry match")
        if rows: org=rows[0][0]
    if jurisdiction:
        rows=conn.execute(
            "SELECT jurisdiction_id FROM htdoc.jurisdictions WHERE lower(btrim(name))=lower(btrim(%s))",
            (jurisdiction,)).fetchall()
        if len(rows)>1: raise RuntimeError("Ambiguous exact jurisdiction registry match")
        if rows: jur=rows[0][0]
    # Missing exact matches remain NULL; this module never creates registry rows.
    return org,jur

def persist_plan_in_transaction(conn, p):
    """Apply plan in caller's open transaction. NEVER commits; caller must rollback."""
    validate_plan(p)
    t=p["target_tables"]
    doc=dict(t["htdoc.documents"]["row"])
    doc["issuing_org_id"],doc["jurisdiction_id"]=_registry_ids(conn,doc)
    existing_rows=conn.execute(
        """SELECT document_id,stable_key,source_sha256 FROM htdoc.documents
           WHERE stable_key=%s OR source_sha256=%s FOR UPDATE""",
        (doc["stable_key"],EXPECTED_SHA)).fetchall()
    if len(existing_rows)>1:
        raise RuntimeError("Stable key/source SHA resolve to multiple document rows")
    if existing_rows:
        old=existing_rows[0]
        if old[1] != doc["stable_key"] or (old[2] or "").strip().lower()!=EXPECTED_SHA:
            raise RuntimeError("Existing stable_key/source_sha256 identity conflict")
        did=old[0]
    else:
        cols=list(DOC_COLS)
        vals=[]
        for c in cols:
            v=doc.get(c)
            if c=="title_local" or c=="metadata": v=_jsonb(v or {})
            vals.append(v)
        sql=f"INSERT INTO htdoc.documents ({','.join(cols)}) VALUES ({','.join(['%s']*len(cols))}) RETURNING document_id"
        did=conn.execute(sql,vals).fetchone()[0]

    page_ids={}
    for r in t["htdoc.document_pages"]["rows"]:
        cols=["document_id"]+list(PAGE_COLS)
        vals=[did]+[(_jsonb(r.get(c) or {}) if c=="page_metadata" else r.get(c)) for c in PAGE_COLS]
        updates=[f"{c}=EXCLUDED.{c}" for c in PAGE_COLS if c!="page_number"]
        sql=f"INSERT INTO htdoc.document_pages ({','.join(cols)}) VALUES ({','.join(['%s']*len(cols))}) ON CONFLICT (document_id,page_number) DO UPDATE SET {','.join(updates)} RETURNING page_id"
        page_ids[r["page_number"]]=conn.execute(sql,vals).fetchone()[0]

    for r in t["htdoc.evidence_records"]["rows"]:
        eid=uuid.UUID(r["evidence_id"])
        pid=page_ids[r["page_number"]]
        prior=conn.execute(
            """SELECT document_id,page_id,evidence_type,field_path,evidence_text,page_number,
                      bbox,source_model,confidence,verification_status,provenance
               FROM htdoc.evidence_records WHERE evidence_id=%s FOR UPDATE""",
            (eid,)).fetchone()
        expected=[did,pid,r.get("evidence_type"),r.get("field_path"),r.get("evidence_text"),
                  r.get("page_number"),r.get("bbox"),r.get("source_model"),r.get("confidence"),
                  r.get("verification_status"),r.get("provenance") or {}]
        if prior:
            # Exact replay is accepted; differing content or ownership is immutable conflict.
            if list(prior) != expected:
                raise RuntimeError("Evidence ID exists with different content/ownership; refusing overwrite")
            continue
        vals=[did,pid]+[(_jsonb(r.get(c)) if c=="provenance" else (_jsonb(r.get(c)) if c=="bbox" and r.get(c) is not None else r.get(c))) for c in EV_COLS]
        cols=["document_id","page_id"]+list(EV_COLS)
        sql=f"INSERT INTO htdoc.evidence_records ({','.join(cols)}) VALUES ({','.join(['%s']*len(cols))})"
        conn.execute(sql,vals)

    for r in t["htdoc.document_identifiers"]["rows"]:
        conn.execute("""INSERT INTO htdoc.document_identifiers
          (document_id,identifier_type,identifier_value,normalized_value,issuing_authority,evidence_id)
          VALUES (%s,%s,%s,%s,%s,%s)
          ON CONFLICT (identifier_type,normalized_value,document_id)
          DO UPDATE SET identifier_value=EXCLUDED.identifier_value,
            issuing_authority=EXCLUDED.issuing_authority,evidence_id=EXCLUDED.evidence_id""",
          (did,r["identifier_type"],r["identifier_value"],r["normalized_value"],
           r.get("issuing_authority"),uuid.UUID(r["evidence_id"])))

    for r in t["htdoc.document_dates"]["rows"]:
        key=f"date:{did}:{r['date_type']}:{r['date_value']}:{r.get('date_text')}"
        _lock(conn,key)
        found=conn.execute("""SELECT document_date_id FROM htdoc.document_dates
          WHERE document_id=%s AND date_type=%s AND date_value=%s
          AND COALESCE(date_text,'')=COALESCE(%s,'') FOR UPDATE""",
          (did,r["date_type"],r["date_value"],r.get("date_text"))).fetchall()
        if len(found)>1: raise RuntimeError("Duplicate exact date rows already exist")
        if found:
            conn.execute("""UPDATE htdoc.document_dates SET calendar_system=%s,evidence_id=%s,confidence=%s
              WHERE document_date_id=%s""",
              (r["calendar_system"],uuid.UUID(r["evidence_id"]),r.get("confidence"),found[0][0]))
        else:
            conn.execute("""INSERT INTO htdoc.document_dates
              (document_id,date_type,date_value,date_text,calendar_system,evidence_id,confidence)
              VALUES (%s,%s,%s,%s,%s,%s,%s)""",
              (did,r["date_type"],r["date_value"],r.get("date_text"),r["calendar_system"],
               uuid.UUID(r["evidence_id"]),r.get("confidence")))

    for r in t["htdoc.document_parties"]["rows"]:
        key="party:"+":".join([str(did),r["person_name"],r["role"],r.get("designation") or ""])
        _lock(conn,key)
        found=conn.execute("""SELECT party_id FROM htdoc.document_parties
          WHERE document_id=%s AND person_name=%s AND role=%s
          AND COALESCE(designation,'')=COALESCE(%s,'') FOR UPDATE""",
          (did,r["person_name"],r["role"],r.get("designation"))).fetchall()
        if len(found)>1: raise RuntimeError("Duplicate exact signatory rows already exist")
        meta=_jsonb(r.get("party_metadata") or {})
        if found:
            conn.execute("""UPDATE htdoc.document_parties
              SET organization_id=NULL,jurisdiction_id=NULL,evidence_id=NULL,party_metadata=%s
              WHERE party_id=%s""",(meta,found[0][0]))
        else:
            conn.execute("""INSERT INTO htdoc.document_parties
              (document_id,person_name,role,designation,organization_id,jurisdiction_id,evidence_id,party_metadata)
              VALUES (%s,%s,%s,%s,NULL,NULL,NULL,%s)""",
              (did,r["person_name"],r["role"],r.get("designation"),meta))

    event=p["indexing_outbox"]["entity_key"]
    _lock(conn,"outbox:"+event)
    out=p["indexing_outbox"]
    payload={"event_key":event,"stable_key":event,"source_sha256":EXPECTED_SHA,
             "document_id":str(did),"reason":"phase2e_step21b_document_persistence"}
    prior=conn.execute("""SELECT outbox_id FROM htrag.indexing_outbox
      WHERE entity_type='document' AND operation='upsert'
      AND payload->>'event_key'=%s FOR UPDATE""",(event,)).fetchall()
    if len(prior)>1: raise RuntimeError("Duplicate outbox event_key rows already exist")
    if not prior:
        conn.execute("""INSERT INTO htrag.indexing_outbox
          (entity_type,entity_id,operation,payload,status,attempts)
          VALUES ('document',%s,'upsert',%s,'pending',0)""",(did,_jsonb(payload)))
    return {"document_id":str(did),"pages":len(page_ids),"evidence":len(t["htdoc.evidence_records"]["rows"]),
            "identifiers":len(t["htdoc.document_identifiers"]["rows"]),
            "dates":len(t["htdoc.document_dates"]["rows"]),
            "parties":len(t["htdoc.document_parties"]["rows"]),
            "outbox_event_key":event,"transaction_committed":False}
