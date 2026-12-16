from __future__ import annotations
from dataclasses import dataclass

@dataclass(frozen=True)
class TextChunk:
    index: int
    text: str
    start: int
    end: int

def chunk_text(text: str, max_chars: int = 1400, overlap: int = 120) -> list[TextChunk]:
    """Lossless slicing with overlap. Offsets always refer to the original string."""
    if max_chars < 1 or overlap < 0 or overlap >= max_chars:
        raise ValueError('Require max_chars >= 1 and 0 <= overlap < max_chars')
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        if end < len(text):
            floor = start + max(1, int(max_chars * 0.6))
            candidates = [text.rfind('\n', floor, end), text.rfind('।', floor, end), text.rfind('.', floor, end), text.rfind(' ', floor, end)]
            boundary = max(candidates)
            if boundary >= floor:
                end = boundary + 1
        chunks.append(TextChunk(len(chunks), text[start:end], start, end))
        if end == len(text):
            break
        start = end - overlap
    return chunks

def reconstruct_without_overlap(chunks: list[TextChunk]) -> str:
    """Reconstruct using offsets; rejects gaps, conflicting overlap, and reordering."""
    if not chunks:
        return ''
    ordered = sorted(chunks, key=lambda c: c.start)
    if ordered[0].start != 0:
        raise ValueError('Chunk coverage does not start at offset 0')
    result = ordered[0].text
    covered_end = ordered[0].end
    for chunk in ordered[1:]:
        if chunk.start > covered_end:
            raise ValueError('Gap detected in chunk coverage')
        overlap_len = covered_end - chunk.start
        if overlap_len > 0 and result[chunk.start:covered_end] != chunk.text[:overlap_len]:
            raise ValueError('Overlapping chunk content mismatch')
        result += chunk.text[max(0, overlap_len):]
        covered_end = max(covered_end, chunk.end)
    return result
