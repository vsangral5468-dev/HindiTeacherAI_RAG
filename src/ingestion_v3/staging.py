"""Bounded-batch, replayable local JSONL staging for ingestion_v3.

This is a local staging primitive only. It does not publish to PostgreSQL/Qdrant.
A restart replays the source iterator from the beginning. Previously committed
batch files are verified byte-for-byte and skipped, making replay deterministic.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Iterable, Iterator, Mapping, Any, Union

class SourceChangedError(RuntimeError):
    """Raised when source bytes differ before and after staging."""


def sha256_file(path: Union[str, Path], block_size: int = 1024 * 1024) -> str:
    if block_size <= 0:
        raise ValueError("block_size must be positive")
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while True:
            block = stream.read(block_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


class StagingConflictError(RuntimeError):
    """Existing staged batch differs from the replayed source batch."""


class StagingIntegrityError(RuntimeError):
    """Staging manifest or batch content failed integrity verification."""


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        default=str,
    )


def _record_dict(record: Any) -> dict:
    if is_dataclass(record):
        value = asdict(record)
    elif isinstance(record, Mapping):
        value = dict(record)
    else:
        raise TypeError("Each staged record must be a dataclass or mapping")
    return value


# Windows security scanners, indexers, and other processes can briefly hold
# a destination file without indicating a permanent permissions problem.
# Retry only PermissionError; all other failures remain immediate.
_ATOMIC_REPLACE_ATTEMPTS = 6
_ATOMIC_REPLACE_INITIAL_DELAY_SECONDS = 0.05
_ATOMIC_REPLACE_MAX_DELAY_SECONDS = 0.8


def _replace_with_retry(temp_name: str, destination: Path) -> None:
    delay = _ATOMIC_REPLACE_INITIAL_DELAY_SECONDS
    for attempt in range(_ATOMIC_REPLACE_ATTEMPTS):
        try:
            os.replace(temp_name, destination)
            return
        except PermissionError:
            if attempt + 1 >= _ATOMIC_REPLACE_ATTEMPTS:
                raise
            import time
            time.sleep(delay)
            delay = min(delay * 2, _ATOMIC_REPLACE_MAX_DELAY_SECONDS)


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        _replace_with_retry(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _atomic_json(path: Path, payload: dict) -> None:
    _atomic_write(path, (_canonical_json(payload) + "\n").encode("utf-8"))


def _safe_session_name(value: str) -> str:
    if not value or not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", value):
        raise ValueError("session_name must use 1-100 safe filename characters")
    if value in {".", ".."}:
        raise ValueError("invalid session_name")
    return value


def stable_record_id(source_sha256: str, record: Mapping[str, Any]) -> str:
    """Stable identity for one source locator/content pair."""
    locator = str(record.get("locator", ""))
    text = str(record.get("text", ""))
    material = f"{source_sha256}\0{locator}\0{text}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()


class LocalBatchStager:
    """Stage an iterable in bounded batches and support deterministic replay.

    The iterable is consumed once per invocation. To resume after interruption,
    call stage() again with a fresh iterator over the same unchanged source.
    Only one batch plus JSON serialization buffers are retained at a time.
    """

    def __init__(
        self,
        staging_root: Union[str, Path],
        session_name: str,
        source_path: Union[str, Path],
        *,
        batch_size: int = 500,
    ):
        if batch_size < 1 or batch_size > 100_000:
            raise ValueError("batch_size must be between 1 and 100000")
        self.root = Path(staging_root) / _safe_session_name(session_name)
        self.source_path = Path(source_path)
        self.batch_size = batch_size
        self.manifest_path = self.root / "manifest.json"

    def _load_manifest(self, source_hash: str) -> dict:
        if not self.manifest_path.exists():
            return {
                "schema_version": 1,
                "session_name": self.root.name,
                "source_sha256": source_hash,
                "batch_size": self.batch_size,
                "status": "IN_PROGRESS",
                "committed_batches": [],
                "record_count": 0,
            }
        try:
            manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise StagingIntegrityError("Cannot read staging manifest") from exc
        if manifest.get("schema_version") != 1:
            raise StagingIntegrityError("Unsupported staging manifest version")
        if manifest.get("source_sha256") != source_hash:
            raise StagingConflictError("Source hash differs from existing staging session")
        if manifest.get("batch_size") != self.batch_size:
            raise StagingConflictError("Batch size differs from existing staging session")
        return manifest

    def _verify_existing_batch(self, path: Path, expected: bytes) -> None:
        if not path.exists():
            raise StagingIntegrityError(f"Manifest references missing batch: {path.name}")
        actual = path.read_bytes()
        if hashlib.sha256(actual).digest() != hashlib.sha256(expected).digest():
            raise StagingConflictError(f"Replayed data differs from staged batch: {path.name}")

    def stage(self, records: Iterable[Any]) -> dict:
        before = sha256_file(self.source_path)
        self.root.mkdir(parents=True, exist_ok=True)
        manifest = self._load_manifest(before)
        committed = {int(item["batch_index"]): item for item in manifest["committed_batches"]}

        batch = []
        batch_index = 0
        observed_records = 0

        def commit_batch(items: list, index: int) -> None:
            lines = []
            for raw in items:
                row = _record_dict(raw)
                row["record_id"] = stable_record_id(before, row)
                lines.append(_canonical_json(row))
            payload = ("\n".join(lines) + "\n").encode("utf-8")
            digest = hashlib.sha256(payload).hexdigest()
            batch_path = self.root / f"batch_{index:08d}.jsonl"

            if index in committed:
                entry = committed[index]
                if entry.get("sha256") != digest or entry.get("record_count") != len(items):
                    raise StagingConflictError(f"Replay mismatch for batch {index}")
                self._verify_existing_batch(batch_path, payload)
                return

            if batch_path.exists():
                # Orphan from a crash after batch rename but before manifest update.
                self._verify_existing_batch(batch_path, payload)
            else:
                _atomic_write(batch_path, payload)

            entry = {
                "batch_index": index,
                "file": batch_path.name,
                "sha256": digest,
                "record_count": len(items),
            }
            manifest["committed_batches"].append(entry)
            manifest["committed_batches"].sort(key=lambda x: x["batch_index"])
            manifest["record_count"] = sum(
                int(x["record_count"]) for x in manifest["committed_batches"]
            )
            manifest["status"] = "IN_PROGRESS"
            _atomic_json(self.manifest_path, manifest)
            committed[index] = entry

        for record in records:
            batch.append(record)
            observed_records += 1
            if len(batch) >= self.batch_size:
                commit_batch(batch, batch_index)
                batch_index += 1
                batch = []

        if batch:
            commit_batch(batch, batch_index)
            batch_index += 1

        after = sha256_file(self.source_path)
        if before != after:
            raise SourceChangedError(
                f"Source changed during staging: before={before}; after={after}"
            )

        # Detect replay truncation: all committed batch indices must be represented.
        expected_indices = set(range(batch_index))
        if set(committed) != expected_indices:
            raise StagingIntegrityError(
                "Replay did not reproduce the complete previously staged batch set"
            )

        manifest["status"] = "COMPLETE"
        manifest["record_count"] = observed_records
        manifest["batch_count"] = batch_index
        _atomic_json(self.manifest_path, manifest)
        return manifest


def iter_staged_records(session_dir: Union[str, Path]) -> Iterator[dict]:
    """Read staged batches in manifest order, verifying each batch digest."""
    root = Path(session_dir)
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in sorted(manifest.get("committed_batches", []), key=lambda x: x["batch_index"]):
        path = root / entry["file"]
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != entry["sha256"]:
            raise StagingIntegrityError(f"Batch checksum mismatch: {path.name}")
        for line in payload.decode("utf-8").splitlines():
            if line:
                yield json.loads(line)
