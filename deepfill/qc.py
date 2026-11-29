"""Automated QC on a filled variables file. Exits non-zero on any hard failure so it can gate a pipeline:

    python -m deepfill run ... --limit 300 && python -m deepfill qc ... && python -m deepfill run ...
"""
from __future__ import annotations

import csv
import random
from collections import Counter

from . import clean, spam
from .config import Vertical


def qc(path: str, v: Vertical, sample: int = 40, concentration: float = 0.15) -> tuple[list[str], str]:
    """Return (hard_failures, report_text)."""
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    names = ["firstName", "companyShort"] + [x.name for x in v.variables]
    fallbacks = {x.name: x.fallback for x in v.variables}
    fallbacks.update({"firstName": v.first_name_fallback, "companyShort": v.company_fallback})
    hard, warn, lines = [], [], [f"QC {path}: {len(rows)} rows", ""]

    for i, r in enumerate(rows, start=2):  # row 1 is the header
        for n in names:
            val = r.get(n, "")
            where = f"row {i} {n}={val!r}"
            if not val.strip():
                hard.append(f"{where}: blank")
            if spam.has_currency(val):
                hard.append(f"{where}: currency sign")
            if clean.shouty(val):
                hard.append(f"{where}: ALL CAPS")
            if clean.has_legal_suffix(val):
                hard.append(f"{where}: legal suffix")
            hits = spam.spam_hits(val, set(v.spam_extra))
            if hits and val != fallbacks.get(n):
                hard.append(f"{where}: spam word {hits}")
            if clean.non_ascii(val):
                warn.append(f"{where}: odd characters")
        cs = r.get("companyShort", "").lower()
        for x in v.variables:  # a variable that just repeats the company name is a leak, not research
            if cs and cs not in (v.company_fallback.lower(),) and r.get(x.name, "").lower() == cs:
                warn.append(f"row {i} {x.name}: same as companyShort")

    lines.append("Distribution (top 5 per variable):")
    for n in names[1:]:
        counts = Counter(r.get(n, "") for r in rows)
        top = ", ".join(f"{val!r} {c}" for val, c in counts.most_common(5))
        lines.append(f"  {n}: {top}")
        for val, c in counts.most_common(3):
            if rows and val != fallbacks.get(n) and c / len(rows) > concentration and len(rows) >= 50:
                warn.append(f"{n}={val!r} on {c / len(rows):.0%} of rows (over-concentrated?)")

    conf = Counter(r.get("confidence", "") for r in rows)
    lines += ["", "Confidence: " + ", ".join(f"{k} {c}" for k, c in conf.most_common()), ""]
    lines.append(f"HARD FAILURES: {len(hard)}")
    lines += [f"  {h}" for h in hard[:50]]
    lines.append(f"WARNINGS: {len(warn)}")
    lines += [f"  {w}" for w in warn[:50]]
    lines += ["", f"Read-aloud sample ({min(sample, len(rows))} rows):"]
    for r in random.Random(7).sample(rows, min(sample, len(rows))):
        lines.append(f"  [{r.get('confidence', '?'):6}] {r.get('readAloud', '')}")
    return hard, "\n".join(lines)
