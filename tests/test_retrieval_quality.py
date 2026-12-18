import importlib.util
import sys
import types
from pathlib import Path

# This module exercises lexical helpers from the legacy text retriever. Load it
# with isolated Qdrant/config stubs, then restore sys.modules so these test-only
# dependencies cannot contaminate other test modules during pytest collection.
src_root = Path(__file__).resolve().parents[1] / "src"
_missing = object()
_module_names = (
    "qdrant_client",
    "text_rag_v1",
    "text_rag_v1.config",
    "text_rag_v1.retrieve",
)
_previous_modules = {name: sys.modules.get(name, _missing) for name in _module_names}

qdrant_stub = types.ModuleType("qdrant_client")
qdrant_stub.QdrantClient = object


class _Filter:
    def __init__(self, must=None):
        self.must = must or []


class _FieldCondition:
    def __init__(self, key=None, match=None):
        self.key, self.match = key, match


class _MatchValue:
    def __init__(self, value=None):
        self.value = value


qdrant_stub.models = types.SimpleNamespace(
    Filter=_Filter, FieldCondition=_FieldCondition, MatchValue=_MatchValue
)

config_stub = types.ModuleType("text_rag_v1.config")
config_stub.QDRANT_DIR = Path(".")
config_stub.FTS_DB = Path(".")
config_stub.REPORT_DIR = Path(".")
config_stub.COLLECTION = "test"
config_stub.VECTOR_SIZE = 1024
config_stub.EMBED_MODEL = "bge-m3:latest"
config_stub.GEN_MODEL = "gemma3:4b"
config_stub.EMBED_URL = "http://127.0.0.1:11434/api/embed"
config_stub.CHAT_URL = "http://127.0.0.1:11434/api/chat"

pkg = types.ModuleType("text_rag_v1")
pkg.__path__ = [str(src_root / "text_rag_v1")]

try:
    sys.path.insert(0, str(src_root))
    sys.modules["qdrant_client"] = qdrant_stub
    sys.modules["text_rag_v1"] = pkg
    sys.modules["text_rag_v1.config"] = config_stub

    spec = importlib.util.spec_from_file_location(
        "text_rag_v1.retrieve",
        src_root / "text_rag_v1" / "retrieve.py",
    )
    if spec is None or spec.loader is None:
        raise ImportError("Could not load src/text_rag_v1/retrieve.py")

    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
finally:
    for name, previous in _previous_modules.items():
        if previous is _missing:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = previous
    try:
        sys.path.remove(str(src_root))
    except ValueError:
        pass


def test_lexical_query_has_strict_and_broad_variants():
    variants = mod.lexical_query_variants("Sodium chloride electron transfer")
    kinds = [kind for _, _, kind in variants]
    assert "lexical_and" in kinds
    assert "lexical_phrase" in kinds
    assert "lexical_or" in kinds
    and_query = next(q for q, _, kind in variants if kind == "lexical_and")
    assert " AND " in and_query
    assert '"Sodium"' in and_query


def test_phrase_query_generation_handles_devanagari_marks():
    variants = mod.lexical_query_variants("परमाणु की संरचना")
    assert variants
    assert any("परमाणु" in query for query, _, _ in variants)


def test_plan_json_extraction_tolerates_fences():
    parsed = mod._extract_json_object('\\x60\\x60\\x60json\\n{"search_queries":["mass conservation"]}\\n\\x60\\x60\\x60')
    assert parsed["search_queries"] == ["mass conservation"]

def test_exact_content_deduplication_keeps_highest_ranked():
    rows = [
        {"record_id": "a", "content": "Same   page text", "rrf_score": 0.2},
        {"record_id": "b", "content": "same page text", "rrf_score": 0.1},
        {"record_id": "c", "content": "Different evidence", "rrf_score": 0.05},
    ]
    out = mod._dedupe_content(rows)
    assert [r["record_id"] for r in out] == ["a", "c"]


def test_global_evidence_merging_counts_query_coverage():
    from collections import defaultdict

    gh = defaultdict(lambda: {"score": 0.0, "payload": None, "channels": set(), "query_indices": set(), "best_rank": 10**9})
    qh = defaultdict(lambda: defaultdict(lambda: {"score": 0.0, "payload": None, "channels": set(), "best_rank": 10**9}))
    payload = {"record_id": "p12", "content": "Sodium chloride electron transfer", "document_id": "chem", "pdf_page_number": 12}
    mod._add_hit(gh, qh, "p12", payload, "lexical_and", 1, 1.65, 2)
    assert "p12" in qh[2]
    assert "p12" in gh
    assert gh["p12"]["query_indices"] == {2}


def _scope_catalog():
    return [
        {"document_id": "DOC_HINDI_001", "document_filename": "Hindi_Textbook.pdf", "language": "hi"},
        {"document_id": "DOC_ENGLISH_001", "document_filename": "Class 6 English Poorvi Chapter 1 Fables And Folk Tales.pdf", "language": "en"},
    ]


def test_hindi_textbook_question_is_locked_to_hindi_document():
    scope = mod.resolve_retrieval_scope(
        "Explain the main topic of the retrieved Hindi textbook chapter in Hindi",
        _scope_catalog(),
    )
    assert scope["filters"]["document_id"] == "DOC_HINDI_001"
    assert scope["filters"]["language"] == "hi"
    assert scope["scope_mode"] == "constrained"
    assert scope["scope_error"] is None


def test_answer_language_alone_does_not_filter_source_language():
    scope = mod.resolve_retrieval_scope("Explain this answer in Hindi", _scope_catalog())
    assert scope["answer_language"] == "hi"
    assert "language" not in scope["filters"]
    assert scope["scope_mode"] == "global"


def test_pdf_page_is_exact_filter_when_document_is_identified():
    scope = mod.resolve_retrieval_scope("Search Hindi textbook PDF page 5", _scope_catalog())
    assert scope["filters"]["document_id"] == "DOC_HINDI_001"
    assert scope["filters"]["pdf_page_number"] == 5
    assert scope["scope_error"] is None


def test_page_without_document_is_ambiguous_in_multi_document_index():
    scope = mod.resolve_retrieval_scope("What is on PDF page 5?", _scope_catalog())
    assert scope["scope_error"]
    assert scope["filters"]["pdf_page_number"] == 5


def test_printed_page_is_not_mistaken_for_pdf_page():
    scope = mod.resolve_retrieval_scope("Find the printed page 5 in Hindi textbook", _scope_catalog())
    assert scope["scope_error"]
    assert "printed" in scope["scope_error"].lower()


def test_qdrant_filter_contains_all_scope_constraints():
    scope = {"filters": {"document_id": "DOC_HINDI_001", "language": "hi", "pdf_page_number": 5}}
    filt = mod._qdrant_scope_filter(scope)
    values = {c.key: c.match.value for c in filt.must}
    assert values == {"document_id": "DOC_HINDI_001", "language": "hi", "pdf_page_number": 5}


def test_lexical_search_applies_document_language_and_page_filters(tmp_path):
    import sqlite3

    db = tmp_path / "scope_test.sqlite3"
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE evidence (
            record_id TEXT PRIMARY KEY, content TEXT NOT NULL, document_id TEXT,
            document_filename TEXT, language TEXT, pdf_page_number INTEGER,
            evidence_type TEXT, chunk_index INTEGER
        );
        CREATE VIRTUAL TABLE evidence_fts USING fts5(record_id UNINDEXED, content, document_filename);
        INSERT INTO evidence VALUES ('hi5','रामनाथ कहानी','DOC_HINDI_001','Hindi_Textbook.pdf','hi',5,'ocr_text',0);
        INSERT INTO evidence VALUES ('en5','Rama Natha story','DOC_ENGLISH_001','Poorvi.pdf','en',5,'native_text',0);
        INSERT INTO evidence VALUES ('hi6','अगला पाठ','DOC_HINDI_001','Hindi_Textbook.pdf','hi',6,'ocr_text',1);
        INSERT INTO evidence_fts VALUES ('hi5','रामनाथ कहानी','Hindi_Textbook.pdf');
        INSERT INTO evidence_fts VALUES ('en5','Rama Natha story','Poorvi.pdf');
        INSERT INTO evidence_fts VALUES ('hi6','अगला पाठ','Hindi_Textbook.pdf');
    """)
    con.commit()
    con.close()
    old = mod.config.FTS_DB
    mod.config.FTS_DB = db
    try:
        rows = mod.lexical_search(
            '"रामनाथ"',
            20,
            {"filters": {"document_id": "DOC_HINDI_001", "language": "hi", "pdf_page_number": 5}},
        )
        assert [r["record_id"] for r in rows] == ["hi5"]
    finally:
        mod.config.FTS_DB = old
