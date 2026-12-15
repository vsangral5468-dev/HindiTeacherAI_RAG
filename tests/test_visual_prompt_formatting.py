from src.rag_v2.run_visual_captioning import _build_user_prompt, _parse_json


def test_prompt_preserves_literal_json_schema_and_formats_job_fields():
    prompt = _build_user_prompt({
        "document_filename": "Atomic Foundations of Matter.pdf",
        "document_id": "DOC_CHEMISTRY_001",
        "pdf_page_number": 12,
        "region_id": "r_test",
        "candidate_visual_role": "raster_visual_candidate",
        "page_context": "Matter consists of atoms.",
    })
    assert '"visual_summary"' in prompt
    assert '"scientific_explanation"' in prompt
    assert "DOC_CHEMISTRY_001" in prompt
    assert "Atomic Foundations of Matter.pdf" in prompt
    assert "Matter consists of atoms." in prompt


def test_visual_response_json_parser_accepts_expected_shape():
    parsed = _parse_json(
        '{"visual_summary":"A beaker is shown.","objects":[],"observed_labels":[],'
        '"relationships":[],"scientific_explanation":"A simple experiment.","uncertainties":[]}'
    )
    assert parsed is not None
    assert parsed["visual_summary"] == "A beaker is shown."
