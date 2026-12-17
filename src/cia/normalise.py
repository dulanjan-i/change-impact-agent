"""Deterministic normalisation rules. Pure functions, no I/O.

Rule-based first, fuzzy second (resolve.py): rules are explainable and always give the same answer.
Anything a rule cannot parse raises ValueError instead of being guessed.
"""
from __future__ import annotations

import re

_PART = re.compile(r"^([A-Za-z])[-_]?0*(\d+)$")
_LOT = re.compile(r"^(?:MES-)?L-?0*(\d+)$", re.IGNORECASE)
_SERIAL = re.compile(r"^SN-?(\d{4})-?(\d{6})$", re.IGNORECASE)
_DMY = re.compile(r"^(\d{2})\.(\d{2})\.(\d{4})$")
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LEGAL = re.compile(r"\b(gmbh|g\.?m\.?b\.?h\.?|ag|bv|ltd|ab)\b\.?", re.IGNORECASE)


def norm_part_id(ref: str) -> str:
    """'C12' / 'c_0012' / 'C0012' / 'C-0012' -> 'C-0012'."""
    m = _PART.match(ref.strip())
    if not m:
        raise ValueError(f"unparseable part id: {ref!r}")
    return f"{m.group(1).upper()}-{int(m.group(2)):04d}"


def norm_lot_id(ref: str) -> str:
    """'MES-L0007' / 'L0007' / 'L-0007' -> 'L-0007'."""
    m = _LOT.match(ref.strip())
    if not m:
        raise ValueError(f"unparseable lot id: {ref!r}")
    return f"L-{int(m.group(1)):04d}"


def norm_serial(ref: str) -> str:
    """'SN2026000123' / 'SN-2026-000123' -> 'SN-2026-000123'."""
    m = _SERIAL.match(ref.strip())
    if not m:
        raise ValueError(f"unparseable serial: {ref!r}")
    return f"SN-{m.group(1)}-{m.group(2)}"


def norm_date(value: str) -> str | None:
    """'01.03.2025' or '2025-03-01' -> '2025-03-01'. Empty -> None."""
    v = (value or "").strip()
    if not v:
        return None
    if _ISO.match(v):
        return v
    m = _DMY.match(v)
    if not m:
        raise ValueError(f"unparseable date: {value!r}")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"


def supplier_key(name: str) -> str:
    """Comparison key for supplier names: lowercase, no legal suffix, no punctuation.
    'KONDENSATOR GMBH.' and 'Kondensator G.m.b.H.' -> 'kondensator'. Used by entity resolution as the cheap first pass."""
    s = _LEGAL.sub(" ", name.lower())
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(s.split())
