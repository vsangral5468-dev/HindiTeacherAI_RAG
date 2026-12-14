from __future__ import annotations
import hashlib
from pathlib import Path

def sha256_file(path: str | Path, block_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(block_size), b''):
            digest.update(block)
    return digest.hexdigest()

def stable_key(source_sha256: str) -> str:
    if len(source_sha256) != 64 or any(c not in '0123456789abcdefABCDEF' for c in source_sha256):
        raise ValueError('source_sha256 must be a 64-character hexadecimal SHA-256')
    return 'sha256:' + source_sha256.lower()

def stable_unit_id(source_sha256: str, locator: str, content_sha256: str) -> str:
    payload = '\x1f'.join((source_sha256.lower(), locator, content_sha256))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()
