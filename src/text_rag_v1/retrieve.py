from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from qdrant_client import QdrantClient, models

from . import config


RRF_K = 60
DENSE_LIMIT = 32
LEXICAL_LIMIT = 40
PER_SUBQUERY_EVIDENCE = 2


def ollama_chat(messages, model, timeout=180):
    body = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0.0, "num_predict": 1024, "num_ctx": 8192},
        "keep_alive": "30s",
    }
    req = urllib.request.Request(
        config.CHAT_URL,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(f"Ollama chat HTTP {exc.code}: {detail}") from exc
    return ((data.get("message") or {}).get("content") or "").strip()


def _extract_json_object(text: str):
    # The model is asked for JSON only, but tolerate fenced output and brief prose.
    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        return {}
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return {}


def plan_queries(question: str) -> tuple[list[str], list[str]]:
    """Return (all_queries, decomposed_subqueries). Original question is always retained."""
    system = (
        "You are a query planner for a global Hindi-English document library. "
        "Return only JSON in this form: {\"search_queries\":[\"...\"]}. "
        "Create 2 to 4 short, distinct searches, one for each independently needed fact. "
        "Preserve exact people, technical terms, named entities, formulas and key relationships. "
        "Do not answer the question. Do not add a language name or translate the query unless "
        "the user explicitly asks for translation or a particular language. "
        "Do not add speculative synonyms, unrelated topics, or broad generic words. "
        "When a question compares or connects concepts, create separate searches for each concept "
        "and one search for their relationship. Respect source, language, document and page constraints "
        "expressed in the question. Never broaden a constrained request to another document or language."
    )
    try:
        raw = ollama_chat(
            [{"role": "system", "content": system}, {"role": "user", "content": question}],
            config.GEN_MODEL,
            timeout=120,
        )
        obj = _extract_json_object(raw)
        candidates = obj.get("search_queries", [])
        if not isinstance(candidates, list):
            candidates = []
        subs = []
        seen = {question.casefold()}
        for candidate in candidates:
            if not isinstance(candidate, str):
                continue
            query = candidate.strip()
            if len(query) < 3 or query.casefold() in seen:
                continue
            seen.add(query.casefold())
            subs.append(query)
            if len(subs) >= 4:
                break
        if not subs:
            # Safe deterministic fallback: keep the question rather than inventing facets.
            subs = [question]
        all_queries = [question] + [q for q in subs if q.casefold() != question.casefold()]
        return all_queries, subs
    except Exception:
        return [question], [question]


def _unicode_tokens(text: str, max_tokens: int = 16) -> list[str]:
    tokens, current = [], []
    for char in text:
        category = unicodedata.category(char)
        if char.isalnum() or category.startswith("M"):
            current.append(char)
        elif current:
            token = "".join(current).strip()
            if len(token) > 1:
                tokens.append(token)
            current = []
    if current:
        token = "".join(current).strip()
        if len(token) > 1:
            tokens.append(token)
    unique = []
    seen = set()
    for token in tokens:
        key = token.casefold()
        if key not in seen:
            seen.add(key)
            unique.append(token)
    return unique[:max_tokens]


def lexical_query_variants(text: str) -> list[tuple[str, float, str]]:
    """Build precise AND/phrase searches plus a lower-weight broad OR fallback."""
    tokens = _unicode_tokens(text)
    if not tokens:
        return []
    quoted = [f'"{token.replace(chr(34), chr(34) * 2)}"' for token in tokens]
    variants: list[tuple[str, float, str]] = []

    # All terms must occur. This is especially important for technical multi-term facets.
    if len(quoted) >= 2:
        variants.append((" AND ".join(quoted), 1.65, "lexical_and"))

    # Adjacent phrase pairs get a stronger score without requiring the whole query to be contiguous.
    for left, right in zip(tokens, tokens[1:]):
        phrase = f'"{left} {right}"'
        variants.append((phrase, 1.9, "lexical_phrase"))

    # Broad OR is retained, but deliberately weighted lower to reduce unrelated matches.
    variants.append((" OR ".join(quoted), 0.55, "lexical_or"))

    # Remove duplicate MATCH expressions while retaining first/highest priority.
    result = []
    seen = set()
    for expression, weight, kind in variants:
        if expression not in seen:
            seen.add(expression)
            result.append((expression, weight, kind))
    return result



def _normalized_words(text: str) -> set[str]:
    """Normalize filenames/questions for deterministic source-name matching."""
    return set(re.findall(r"[a-z0-9]+|[\u0900-\u097f]+", (text or "").casefold()))


def document_catalog() -> list[dict]:
    """Read the searchable source catalog from the already-built lexical index."""
    connection = sqlite3.connect(f"file:{config.FTS_DB.as_posix()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "SELECT DISTINCT document_id, document_filename, language FROM evidence"
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def resolve_retrieval_scope(question: str, catalog: list[dict]) -> dict:
    """
    Resolve explicit source/page constraints before retrieval.
    'in Hindi' alone is answer-language intent; 'Hindi textbook/book/PDF'
    is source intent. A page number means physical PDF page unless stated otherwise.
    """
    q = (question or "").casefold()
    scope = {
        "filters": {},
        "requested": [],
        "scope_error": None,
        "scope_mode": "global",
        "answer_language": None,
        "limitations": [],
    }

    # Output language is separate from the source language.
    if re.search(r"\b(in|answer|respond|reply)\s+hindi\b|हिंदी\s+में\s+(उत्तर|बताओ|समझाओ)", q):
        scope["answer_language"] = "hi"

    # Explicit document filename/title wins over generic language cues.
    q_norm = " ".join(re.findall(r"[a-z0-9]+|[\u0900-\u097f]+", q))
    explicit_docs = []
    for doc in catalog:
        filename = (doc.get("document_filename") or "").strip()
        stem = re.sub(r"\.[^.]+$", "", filename)
        norm_stem = " ".join(re.findall(r"[a-z0-9]+|[\u0900-\u097f]+", stem.casefold()))
        if norm_stem and norm_stem in q_norm:
            explicit_docs.append(doc)

    # If the filename is not written verbatim, match distinctive title tokens.
    if not explicit_docs:
        generic = {"pdf", "book", "textbook", "chapter", "class", "grade", "hindi", "english", "the"}
        q_words = _normalized_words(q)
        candidates = []
        scored = []
        for doc in catalog:
            stem = re.sub(r"\.[^.]+$", "", doc.get("document_filename") or "")
            words = _normalized_words(stem) - generic
            overlap = words & q_words
            if overlap:
                scored.append((len(overlap) / max(1, len(words)), len(overlap), doc))
        if scored:
            best_score = max((score, count) for score, count, _ in scored)
            candidates = [doc for score, count, doc in scored if (score, count) == best_score]
            explicit_docs = candidates

    if explicit_docs:
        ids = {d.get("document_id") for d in explicit_docs if d.get("document_id")}
        if len(ids) == 1:
            scope["filters"]["document_id"] = next(iter(ids))
            scope["requested"].append("document")
        elif len(ids) > 1:
            scope["scope_error"] = (
                "The requested document name matches more than one indexed source. "
                "Specify the exact PDF filename or a more distinctive title."
            )

    # Detect source language only when the user describes a book/document/source.
    source_language = None
    if re.search(r"(hindi\s+(textbook|text book|book|pdf|document|source)|हिंदी\s*(पाठ्यपुस्तक|किताब|पुस्तक|पीडीएफ))", q):
        source_language = "hi"
    elif re.search(r"(english\s+(textbook|text book|book|pdf|document|source)|अंग्रेज़ी\s*(पाठ्यपुस्तक|किताब|पुस्तक))", q):
        source_language = "en"

    if source_language:
        scope["filters"]["language"] = source_language
        scope["requested"].append("source_language")
        matching = [d for d in catalog if (d.get("language") or "").casefold() == source_language]
        # Generic source description is only unambiguous when one document is indexed.
        if "document_id" not in scope["filters"]:
            unique_ids = {d.get("document_id") for d in matching if d.get("document_id")}
            if len(unique_ids) == 1:
                scope["filters"]["document_id"] = next(iter(unique_ids))
                scope["requested"].append("document")
            elif len(unique_ids) > 1:
                scope["scope_error"] = (
                    f"More than one {source_language} document is indexed. "
                    "Specify which textbook/PDF you mean; retrieval will not mix them."
                )

    # Physical PDF page filter. Printed page is not interchangeable.
    printed_page = re.search(r"(printed\s+page|page\s+printed\s+on|छपा\s*(?:हुआ\s*)?पृष्ठ)\s*(\d+)", q)
    page_match = re.search(r"(?:pdf\s*)?page\s*(\d+)|(?:पृष्ठ|पेज)\s*(\d+)", q)
    if printed_page:
        scope["scope_error"] = (
            "A printed textbook page was requested, but the current index stores PDF page numbers only. "
            "Printed-page mapping must be added before this can be filtered accurately."
        )
    elif page_match:
        page = int(next(g for g in page_match.groups() if g is not None))
        scope["filters"]["pdf_page_number"] = page
        scope["requested"].append("pdf_page")
        if "document_id" not in scope["filters"] and len({d.get("document_id") for d in catalog}) > 1:
            scope["scope_error"] = (
                "A page number was supplied without an unambiguous document. "
                "Specify the textbook/PDF so page results cannot come from another book."
            )

    if re.search(r"\bchapter\b|अध्याय", q):
        scope["limitations"].append(
            "The current text index has document/page metadata but no chapter-boundary metadata; "
            "source filtering is enforced, but chapter-only boundaries cannot yet be guaranteed."
        )
    if scope["filters"]:
        scope["scope_mode"] = "constrained"
    return scope


def _qdrant_scope_filter(scope: dict | None):
    filters = (scope or {}).get("filters") or {}
    conditions = []
    for key, value in filters.items():
        conditions.append(models.FieldCondition(key=key, match=models.MatchValue(value=value)))
    return models.Filter(must=conditions) if conditions else None


def dense_search(client, query: str, limit: int = DENSE_LIMIT, scope: dict | None = None):
    body = json.dumps(
        {"model": config.EMBED_MODEL, "input": [query], "keep_alive": "30s"},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        config.EMBED_URL,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as response:
        obj = json.loads(response.read().decode("utf-8"))
    vectors = obj.get("embeddings") or []
    if len(vectors) != 1 or len(vectors[0]) != config.VECTOR_SIZE:
        raise RuntimeError("Query embedding dimension/count mismatch.")
    return client.query_points(
        collection_name=config.COLLECTION,
        query=vectors[0],
        limit=limit,
        with_payload=True,
        query_filter=_qdrant_scope_filter(scope),
    ).points


def lexical_search(match_expression: str, limit: int = LEXICAL_LIMIT, scope: dict | None = None):
    if not match_expression:
        return []
    connection = sqlite3.connect(f"file:{config.FTS_DB.as_posix()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        clauses = ["evidence_fts MATCH ?"]
        params = [match_expression]
        for key in ("document_id", "language", "pdf_page_number"):
            value = ((scope or {}).get("filters") or {}).get(key)
            if value is not None:
                clauses.append(f"e.{key} = ?")
                params.append(value)
        sql = (
            "SELECT e.record_id,e.content,e.document_id,e.document_filename,e.language,"
            "e.pdf_page_number,e.evidence_type,e.chunk_index,bm25(evidence_fts) AS rank "
            "FROM evidence_fts JOIN evidence e ON e.record_id=evidence_fts.record_id "
            "WHERE " + " AND ".join(clauses) + " ORDER BY rank LIMIT ?"
        )
        params.append(limit)
        rows = connection.execute(sql, tuple(params)).fetchall()
        return [dict(row) for row in rows]
    except sqlite3.OperationalError as exc:
        # FTS5 can reject malformed MATCH syntax. A bad phrase variant must not kill
        # the entire retrieval request; caller will continue with other variants.
        if "syntax error" in str(exc).lower() or "fts5" in str(exc).lower():
            return []
        raise
    finally:
        connection.close()


def _payload_from_point(point):
    return point.payload or {}


def _add_hit(global_hits, query_hits, record_id, payload, channel, rank, weight, query_index):
    if not record_id or not payload:
        return
    contribution = weight / (RRF_K + rank)
    item = global_hits[record_id]
    item["score"] += contribution
    item["payload"] = payload
    item["channels"].add(channel)
    item["query_indices"].add(query_index)
    item["best_rank"] = min(item["best_rank"], rank)

    local = query_hits[query_index][record_id]
    local["score"] += contribution
    local["payload"] = payload
    local["channels"].add(channel)
    local["best_rank"] = min(local["best_rank"], rank)


def _dedupe_content(candidates):
    """Deduplicate same record and exact repeated text while retaining strongest source."""
    out, seen_ids, seen_text = [], set(), set()
    for candidate in candidates:
        rid = candidate["record_id"]
        content = re.sub(r"\s+", " ", (candidate.get("content") or "")).strip().casefold()
        if rid in seen_ids or (content and content in seen_text):
            continue
        seen_ids.add(rid)
        if content:
            seen_text.add(content)
        out.append(candidate)
    return out


def retrieve(question: str, final_limit: int = 12, dense_limit: int = DENSE_LIMIT,
             lexical_limit: int = LEXICAL_LIMIT, per_subquery: int = PER_SUBQUERY_EVIDENCE,
             scope_overrides: dict | None = None):
    if not config.QDRANT_DIR.exists() or not config.FTS_DB.exists():
        raise FileNotFoundError("Text RAG index not found. Run 02_BUILD_TEXT_INDEX.ps1 first.")

    catalog = document_catalog()
    scope = resolve_retrieval_scope(question, catalog)
    if scope_overrides:
        for key in ("document_id", "language", "pdf_page_number"):
            if scope_overrides.get(key) is not None:
                scope["filters"][key] = scope_overrides[key]
                if key not in scope["requested"]:
                    scope["requested"].append(key)
        if scope["filters"]:
            scope["scope_mode"] = "constrained"
        # Explicit document selection resolves ambiguity; language/page alone
        # cannot silently resolve a multi-document source request.
        if "document_id" in scope_overrides:
            scope["scope_error"] = None

    if scope["scope_error"]:
        report = {
            "schema_version": "text-rag-v1-retrieval-1.2",
            "question": question,
            "retrieval_scope": scope,
            "search_queries": [],
            "subqueries": [],
            "coverage": [],
            "returned_evidence": 0,
            "evidence": [],
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        report_path = config.REPORT_DIR / "latest_retrieval_report.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return [], [], [], []

    all_queries, subqueries = plan_queries(question)
    global_hits = defaultdict(lambda: {
        "score": 0.0, "payload": None, "channels": set(),
        "query_indices": set(), "best_rank": 10**9,
    })
    query_hits = defaultdict(lambda: defaultdict(lambda: {
        "score": 0.0, "payload": None, "channels": set(), "best_rank": 10**9,
    }))

    client = QdrantClient(path=str(config.QDRANT_DIR))
    try:
        for query_index, query in enumerate(all_queries):
            # The original whole question remains a useful anchor, but facets receive
            # more weight because they represent independently required facts.
            query_weight = 0.65 if query.casefold() == question.casefold() else 1.0

            for rank, point in enumerate(dense_search(client, query, dense_limit, scope), 1):
                payload = _payload_from_point(point)
                record_id = payload.get("record_id")
                _add_hit(global_hits, query_hits, record_id, payload,
                         "dense", rank, query_weight, query_index)

            for expression, lexical_weight, channel in lexical_query_variants(query):
                try:
                    rows = lexical_search(expression, lexical_limit, scope)
                except Exception:
                    continue
                for rank, row in enumerate(rows, 1):
                    _add_hit(global_hits, query_hits, row.get("record_id"), row,
                             channel, rank, query_weight * lexical_weight, query_index)

        # Build ranked evidence independently for each subquery. This prevents a strong
        # generic facet or one dense-search list from pushing every other fact out.
        selected = []
        selected_ids = set()
        coverage = []
        query_index_by_text = {q: i for i, q in enumerate(all_queries)}
        for subquery in subqueries:
            query_index = query_index_by_text.get(subquery)
            if query_index is None:
                continue
            local = query_hits[query_index]
            ranked_local = sorted(local.items(), key=lambda item: item[1]["score"], reverse=True)
            added = 0
            for record_id, stat in ranked_local:
                payload = stat["payload"] or {}
                if record_id in selected_ids:
                    continue
                selected.append((record_id, stat, subquery))
                selected_ids.add(record_id)
                added += 1
                if added >= per_subquery:
                    break
            coverage.append({
                "query": subquery,
                "candidate_count": len(ranked_local),
                "selected_count": added,
                "top_sources": [
                    {
                        "document": (stat["payload"] or {}).get("document_filename"),
                        "page": (stat["payload"] or {}).get("pdf_page_number"),
                        "record_id": rid,
                    }
                    for rid, stat in ranked_local[:min(5, len(ranked_local))]
                ],
            })

        # For a constrained request, do not use the global fused backfill. The
        # per-subquery candidates already passed the source/page filters; global
        # backfill previously reintroduced unrelated sources into the context.
        if scope["scope_mode"] == "global":
            globally_ranked = sorted(global_hits.items(), key=lambda item: item[1]["score"], reverse=True)
            for record_id, stat in globally_ranked:
                if record_id in selected_ids:
                    continue
                selected.append((record_id, stat, "global_fused"))
                selected_ids.add(record_id)
                if len(selected) >= final_limit:
                    break
        selected = selected[:final_limit]

        result = []
        for rank, (record_id, stat, selected_for) in enumerate(selected, 1):
            payload = stat["payload"] or {}
            result.append({
                "source_id": f"S{rank}",
                "record_id": record_id,
                "rrf_score": round(stat["score"], 7),
                "dense_hits": 1 if "dense" in stat["channels"] else 0,
                "lexical_hits": sum(1 for c in stat["channels"] if c.startswith("lexical_")),
                "retrieval_channels": sorted(stat["channels"]),
                "matched_query_count": len(global_hits.get(record_id, {}).get("query_indices", set())),
                "selected_for": selected_for,
                "content": payload.get("content"),
                "document_id": payload.get("document_id"),
                "document_filename": payload.get("document_filename"),
                "language": payload.get("language"),
                "pdf_page_number": payload.get("pdf_page_number"),
                "chunk_index": payload.get("chunk_index"),
                "evidence_type": payload.get("evidence_type"),
            })

        report = {
            "schema_version": "text-rag-v1-retrieval-1.2",
            "question": question,
            "retrieval_scope": scope,
            "search_queries": all_queries,
            "subqueries": subqueries,
            "coverage": coverage,
            "returned_evidence": len(result),
            "evidence": result,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        report_path = config.REPORT_DIR / "latest_retrieval_report.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return all_queries, subqueries, coverage, result
    finally:
        client.close()


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Global multi-query Hindi-English text RAG retrieval")
    parser.add_argument("question")
    parser.add_argument("--top-k", type=int, default=12)
    parser.add_argument("--per-subquery", type=int, default=PER_SUBQUERY_EVIDENCE)
    parser.add_argument("--dense-k", type=int, default=DENSE_LIMIT)
    parser.add_argument("--lexical-k", type=int, default=LEXICAL_LIMIT)
    parser.add_argument("--no-generate", action="store_true")
    parser.add_argument("--document", help="Exact indexed document_id or filename")
    parser.add_argument("--language", choices=["hi", "en"], help="Restrict source language")
    parser.add_argument("--page", type=int, help="Exact physical PDF page number")
    args = parser.parse_args()

    catalog = document_catalog()
    overrides = {}
    if args.document:
        matches = [
            d for d in catalog
            if args.document.casefold() in (d.get("document_id") or "").casefold()
            or args.document.casefold() in (d.get("document_filename") or "").casefold()
        ]
        ids = {d.get("document_id") for d in matches if d.get("document_id")}
        if len(ids) != 1:
            raise SystemExit(f"--document did not resolve to exactly one indexed document: {args.document}")
        overrides["document_id"] = next(iter(ids))
    if args.language:
        overrides["language"] = args.language
    if args.page is not None:
        if args.page < 1:
            raise SystemExit("--page must be a positive PDF page number.")
        overrides["pdf_page_number"] = args.page

    all_queries, subqueries, coverage, evidence = retrieve(
        args.question,
        scope_overrides=overrides,
        final_limit=max(1, min(args.top_k, 30)),
        dense_limit=max(5, min(args.dense_k, 100)),
        lexical_limit=max(5, min(args.lexical_k, 100)),
        per_subquery=max(1, min(args.per_subquery, 5)),
    )

    print("========== RETRIEVAL SCOPE ==========")
    try:
        saved_report = json.loads((config.REPORT_DIR / "latest_retrieval_report.json").read_text(encoding="utf-8"))
        print(json.dumps(saved_report.get("retrieval_scope", {}), ensure_ascii=False, indent=2))
    except Exception:
        print("Scope report unavailable.")
    print("========== SEARCH PLAN ==========")
    for query in all_queries:
        print("-", query)

    print("========== SUBQUESTION COVERAGE ==========")
    for item in coverage:
        print(f"\nQuery: {item['query']}")
        print(f"Candidates: {item['candidate_count']} | Selected for context: {item['selected_count']}")
        for source in item["top_sources"]:
            print(f"  - {source['document']} | PDF page {source['page']} | {source['record_id']}")

    print("========== GLOBAL RETRIEVED EVIDENCE ==========")
    for item in evidence:
        print(
            f"\n[{item['source_id']}] {item['document_filename']} | PDF page {item['pdf_page_number']} "
            f"| {item['language']} | {item['evidence_type']} "
            f"| channels={','.join(item['retrieval_channels'])} | matched_queries={item['matched_query_count']} "
            f"| selected_for={item['selected_for']}"
        )
        print((item.get("content") or "")[:1800])

    if args.no_generate:
        print("\nRetrieval report saved to:", config.REPORT_DIR / "latest_retrieval_report.json")
        return
    if not evidence:
        print("\nNo matching evidence found or source scope could not be resolved. No answer generated.")
        try:
            report_obj = json.loads((config.REPORT_DIR / "latest_retrieval_report.json").read_text(encoding="utf-8"))
            scope_error = (report_obj.get("retrieval_scope") or {}).get("scope_error")
            if scope_error:
                print("SCOPE ERROR:", scope_error)
        except Exception:
            pass
        return

    context = []
    for item in evidence:
        context.append(
            f"[{item['source_id']}] {item['document_filename']} | PDF page {item['pdf_page_number']} "
            f"| language={item['language']} | type={item['evidence_type']}\n{item['content']}"
        )

    system = (
        "You are a careful Hindi-English textbook tutor. "
        "Answer every part of the user's question separately and clearly. "
        "The retrieval scope has already been enforced. Never infer facts from another document. "

        "STRICT EVIDENCE RULES: "
        "Use only the supplied textbook passages as factual evidence. "
        "Do not introduce outside facts or unsupported explanations. "
        "Every substantive factual claim must have a citation to the exact passage "
        "that directly supports that claim. "
        "Do not cite a passage merely because it comes from the same PDF page "
        "or discusses a nearby topic. "

        "Treat textbook exercises, questions, and hypothetical situations as questions, "
        "not as proof of their answers. "
        "Treat experimental procedures as procedures. Do not claim an experimental "
        "result unless the supplied passage actually reports that result. "
        "Distinguish an example, an instruction, an observation, and a conclusion. "

        "Use the most specific source ID available for each claim. "
        "For claims about sodium, chlorine, and ionic bonding, distinguish which "
        "passage supports each individual step. "
        "If the supplied evidence does not establish a requested detail, explicitly "
        "say that the supplied textbook passages do not establish it. "
        "Do not fill missing evidence using general scientific knowledge. "

        "Do not add an evidence summary, unsupported teaching facts, or follow-up "
        "questions at the end. "
        "Use clear headings when the question contains multiple parts. "
        "Answer in the language used by the user unless asked otherwise."
    )

    user = (
        f"Question:\n{args.question}\n\n"
        "Retrieved evidence selected under the enforced retrieval scope:\n\n"
        + "\n\n---\n\n".join(context)
    )
    answer = ollama_chat(
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        config.GEN_MODEL,
        timeout=600,
    )
    print("\n========== GROUNDED TEXT RAG ANSWER ==========")
    print(answer or "Generation returned empty content.")
    print("\n========== CITATION KEY ==========")
    for item in evidence:
        print(f"[{item['source_id']}] {item['document_filename']} â€” PDF page {item['pdf_page_number']}")


if __name__ == "__main__":
    main()

