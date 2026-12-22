"""Facts about a run that code can trust, saved as JSON in `.e2e-gen/results/`.

Each record carries a hash of the test it is about, so a later edit to the test makes
the record stale instead of silently applying to different code.
"""

import hashlib
import json
from pathlib import Path

from e2e_test_gen.config import RESULTS_DIR


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _path(feature: str, kind: str) -> Path:
    return RESULTS_DIR / f"{feature}.{kind}.json"


def write_record(feature: str, kind: str, data: dict) -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    _path(feature, kind).write_text(json.dumps(data, indent=2, ensure_ascii=False))


def read_record(feature: str, kind: str) -> dict | None:
    path = _path(feature, kind)
    return json.loads(path.read_text()) if path.is_file() else None


def clear_record(feature: str, kind: str) -> None:
    _path(feature, kind).unlink(missing_ok=True)
