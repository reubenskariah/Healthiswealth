"""Load and cache versioned clinical rules and verified citation manifest."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
RULES_PATH = ROOT / "data" / "rules_db.json"
MANIFEST_PATH = ROOT / "data" / "manifest.jsonl"
STRATA_PATH = ROOT / "data" / "strata_meta.json"


@lru_cache(maxsize=1)
def load_rules_db() -> dict[str, Any]:
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_manifest_index() -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for line in MANIFEST_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        index[rec["id"]] = rec
    return index


@lru_cache(maxsize=1)
def load_strata_meta() -> dict[str, Any]:
    return json.loads(STRATA_PATH.read_text(encoding="utf-8"))
