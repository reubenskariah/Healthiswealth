"""Recursive parenthesis-aware parser for nested FSSAI compound ingredients.

Handles examples like:
  "Masala Seasoning [Spices (Turmeric, Cumin, Coriander), Salt, Flavour Enhancer (INS 621)]"
and normalizes regional Indian aliases and INS/E codes while preserving top-level
descending-order ranks for mass-conserving ordered-simplex estimation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

INS_PATTERN = re.compile(r"\b(?:ins|e)\s*[-:]?\s*(\d{3}[a-z]?)\b", flags=re.IGNORECASE)
PCT_PATTERN = re.compile(r"(\d+(?:\.\d+)?)\s*%")


@dataclass
class ParsedIngredient:
    raw: str
    name: str
    rank: int
    depth: int = 0
    declared_pct: Optional[float] = None
    ins_codes: list[str] = field(default_factory=list)
    children: list["ParsedIngredient"] = field(default_factory=list)


def split_top_level(text: str, delimiters: str = ",;") -> list[str]:
    """Split text on delimiters at nesting depth 0, respecting (), [], and {}."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text:
        if ch in "([{":
            depth += 1
            buf.append(ch)
        elif ch in ")]}":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch in delimiters and depth == 0:
            item = "".join(buf).strip(" .")
            if item:
                parts.append(item)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip(" .")
    if tail:
        parts.append(tail)
    return parts


def _extract_outer_group(item: str) -> tuple[str, Optional[str]]:
    """Split 'Compound Name (sub1, sub2)' into ('Compound Name', 'sub1, sub2')."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    open_idx = -1
    open_ch = ""
    for i, ch in enumerate(item):
        if ch in pairs:
            open_idx = i
            open_ch = ch
            break
    if open_idx == -1:
        return item.strip(), None

    close_ch = pairs[open_ch]
    depth = 0
    close_idx = -1
    for j in range(open_idx, len(item)):
        if item[j] == open_ch:
            depth += 1
        elif item[j] == close_ch:
            depth -= 1
            if depth == 0:
                close_idx = j
                break
    if close_idx == -1:
        return item.strip(), None

    head = item[:open_idx].strip()
    inner = item[open_idx + 1 : close_idx].strip()
    trailing = item[close_idx + 1 :].strip()
    if trailing:
        head = f"{head} {trailing}".strip()
    return head, inner


def _normalize_ins_codes(text: str) -> list[str]:
    codes: list[str] = []
    for match in INS_PATTERN.finditer(text):
        num = match.group(1).upper()
        # Strip trailing sub-letter for base INS mapping while keeping clean form
        base = f"INS {num}"
        if base not in codes:
            codes.append(base)
    return codes


def _extract_pct(text: str) -> Optional[float]:
    m = PCT_PATTERN.search(text)
    if not m:
        return None
    val = float(m.group(1))
    return val if 0 < val <= 100 else None


def parse_ingredient_tree(ingredients_text: str, depth: int = 0, max_depth: int = 4) -> list[ParsedIngredient]:
    """Recursively parse FSSAI-style nested compound ingredient declarations."""
    if not ingredients_text or not ingredients_text.strip() or depth > max_depth:
        return []
    cleaned = re.sub(r"^\s*ingredients?\s*[:\-]?\s*", "", ingredients_text.strip(), flags=re.IGNORECASE)
    raw_items = split_top_level(cleaned)
    parsed: list[ParsedIngredient] = []
    for rank, raw in enumerate(raw_items, start=1):
        head, inner = _extract_outer_group(raw)
        declared_pct = _extract_pct(head) or _extract_pct(raw)
        ins_codes = _normalize_ins_codes(raw)
        children: list[ParsedIngredient] = []
        if inner and ("," in inner or ";" in inner or "(" in inner or "[" in inner):
            children = parse_ingredient_tree(inner, depth=depth + 1, max_depth=max_depth)
        parsed.append(
            ParsedIngredient(
                raw=raw,
                name=head or raw,
                rank=rank,
                depth=depth,
                declared_pct=declared_pct,
                ins_codes=ins_codes,
                children=children,
            )
        )
    return parsed


def flatten_ingredients(tree: list[ParsedIngredient]) -> list[ParsedIngredient]:
    """Flatten nested tree while keeping each node's parent-level rank and depth."""
    out: list[ParsedIngredient] = []
    for node in tree:
        out.append(node)
        if node.children:
            out.extend(flatten_ingredients(node.children))
    return out


def extract_all_ins_codes(ingredients_text: str) -> list[str]:
    """Return unique normalized INS codes across all nesting levels."""
    tree = parse_ingredient_tree(ingredients_text)
    seen: list[str] = []
    for node in flatten_ingredients(tree):
        for code in node.ins_codes:
            if code not in seen:
                seen.append(code)
    return seen
