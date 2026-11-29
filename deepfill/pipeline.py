"""The DeepFill pipeline: research each company once, fill every contact, never leave a blank.

    leads.csv ─► group by company domain ─► fetch site ─► one LLM call per firm ─► verify quotes
              ─► code rules + spam checks ─► fallback where needed ─► <name>_vars.csv
"""
from __future__ import annotations

import csv
import json
import re
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import clean, fetch, spam
from .config import Vertical
from .llm import LLM, BudgetStop

OUT_COLS = ["firstName", "companyShort"]
META_COLS = ["confidence", "evidence", "notes", "offNiche", "siteStatus", "readAloud"]
RANK = {"high": 2, "medium": 1, "low": 0}


# ----------------------------------------------------------------------------- prompt

def build_prompt(v: Vertical, company: str, url: str, places: list[str], blob: str) -> str:
    lines = []
    for var in v.variables:
        rule = f'"{var.name}": {{"value": ..., "quote": ...}}  {var.ask} Max {var.max_words} words.'
        if var.choices:
            rule += f" Pick only from: {', '.join(var.choices)}."
        lines.append("   " + rule)
    return f"""You read a company's own website and pull out facts for a short, friendly cold email to its owner.
Values must be the words the OWNER would say out loud, never brochure wording, never a list of everything they do.

The company should be: {v.firm_description}
Company in our list: {company}   Website: {url}
Where our contacts are based (from the list, may be messy): {", ".join(places) or "unknown"}

Return JSON with exactly these keys:
"site_ok": false if the pages are an error page, a parked domain, or clearly a different business; else true.
"off_niche": true if this is not {v.firm_description}. {v.off_niche}
"off_niche_reason": a few words, or "".
"companyShort": the name they'd use on the phone. No Ltd/LLC/Inc, no "The", no tagline, normal capitalisation.
{chr(10).join(lines)}

For every "quote", copy the exact words from the pages that support the value (under 20 words), or "" if you guessed.
If a value is not on the pages, return "" for it. Never invent. Never use $ signs.

PAGES:
{blob}"""


# ----------------------------------------------------------------------------- research (one firm)

def firm_key(row: dict, cols: dict) -> str:
    u = (row.get(cols["url"]) or "").strip().lower()
    u = re.sub(r"^https?://", "", u).replace("www.", "", 1).split("/")[0]
    return u or (row.get(cols["email"]) or "@").split("@")[-1].lower()


def research(v: Vertical, llm: LLM, fetcher, key: str, rows: list[dict]) -> dict:
    cols = v.columns
    r0 = rows[0]
    company, url = r0.get(cols["company"], ""), r0.get(cols["url"]) or key
    places = sorted({(r.get(cols["city"]) or "").strip() for r in rows if (r.get(cols["city"]) or "").strip()})[:8]
    ev = {"key": key, "company": company, "url": url}
    try:
        pages, status = fetch.site_pages(fetcher, url, v.nav, v.priority, v.default_paths)
    except Exception as e:  # noqa: BLE001
        pages, status = {}, "dead"
        ev["fetch_error"] = str(e)[:120]
    ev["status"], ev["pages"] = status, list(pages)
    if status != "ok":
        return ev  # don't pay an LLM to read a dead site; fallbacks will fill the row

    answer = llm.json(build_prompt(v, company, url, places, fetch.page_blob(pages)), key=key)
    text = clean.norm("\n".join(pages.values()))
    for var in v.variables:  # is the supporting quote really on the site?
        item = answer.get(var.name) or {}
        if isinstance(item, str):
            item = {"value": item, "quote": ""}
        q = clean.norm(item.get("quote", ""))
        item["verified"] = bool(q) and (q in text or q[:40] in text)
        answer[var.name] = item
    ev["llm"] = answer
    return ev


# ----------------------------------------------------------------------------- code rules (one row)

def _check(value: str, v: Vertical) -> list[str]:
    problems = []
    hits = spam.spam_hits(value, set(v.spam_extra))
    if hits:
        problems.append(f"spam word {', '.join(hits)}")
    if spam.has_currency(value):
        problems.append("currency sign")
    if clean.shouty(value):
        problems.append("ALL CAPS")
    if clean.has_legal_suffix(value):
        problems.append("legal suffix")
    return problems


def fill_row(row: dict, ev: dict, v: Vertical) -> dict:
    cols, llm = v.columns, ev.get("llm") or {}
    out, notes, evidence, conf = {}, [], [], []

    out["firstName"] = clean.first_name(row.get(cols["first_name"], ""), row.get(cols["email"], "")) \
        or v.first_name_fallback
    if out["firstName"] == v.first_name_fallback:
        notes.append("firstName: fallback")

    cs = clean.company_short(llm.get("companyShort") or "", v.descriptors) \
        or clean.company_short(row.get(cols["company"], ""), v.descriptors)
    if not cs or _check(cs, v):
        if cs:
            notes.append(f"companyShort {cs!r}: {'; '.join(_check(cs, v))} -> fallback")
        cs = v.company_fallback
    out["companyShort"] = cs

    for var in v.variables:
        item = llm.get(var.name) or {}
        value = (item.get("value") or "").strip()
        if var.kind == "area":
            value = clean.clean_area(value)
        else:
            value = clean.fix_caps(value).strip(" .")
        if value and var.choices and value.lower() not in {c.lower() for c in var.choices}:
            notes.append(f"{var.name} {value!r}: not in choices")
            value = ""
        if value and len(value.split()) > var.max_words:
            notes.append(f"{var.name}: over {var.max_words} words")
            value = ""
        if value:
            problems = _check(value, v)
            if problems:
                notes.append(f"{var.name} {value!r}: {'; '.join(problems)}")
                value = ""
        if not value:
            out[var.name] = var.fallback
            conf.append("low")
        else:
            out[var.name] = value
            conf.append("high" if item.get("verified") else "medium")
            if item.get("quote"):
                evidence.append(f"{var.name}: \"{item['quote']}\"")

    out["confidence"] = min(conf, key=RANK.get) if conf else "low"
    out["evidence"] = " | ".join(evidence)
    out["notes"] = "; ".join(notes)
    out["offNiche"] = llm.get("off_niche_reason") or ("yes" if llm.get("off_niche") else "")
    out["siteStatus"] = ev.get("status", "")
    out["readAloud"] = v.read_aloud.format(**out)
    return out


# ----------------------------------------------------------------------------- run

def load_cache(path: Path) -> dict:
    cache = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                ev = json.loads(line)
                cache[ev["key"]] = ev
            except (ValueError, KeyError):
                pass  # a half-written line from a crash: just research that firm again
    return cache


def run(v: Vertical, llm: LLM, fetcher, input_csv: str | Path, out_dir: str | Path,
        limit: int | None = None, log=print) -> Path:
    out_dir = Path(out_dir)
    cache_path = out_dir / "cache" / "firms.jsonl"
    cache_path.parent.mkdir(parents=True, exist_ok=True)

    with open(input_csv, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    by_firm = defaultdict(list)
    for r in rows:
        by_firm[firm_key(r, v.columns)].append(r)
    keys = list(by_firm)[:limit] if limit else list(by_firm)
    cache = load_cache(cache_path)
    todo = [k for k in keys if k not in cache]
    start_spend = llm.ledger.spent()
    log(f"{len(keys)} firms / {sum(len(by_firm[k]) for k in keys)} contacts | {len(keys) - len(todo)} cached | "
        f"${start_spend:.2f} of ${llm.ledger.cap:.2f} spent")

    lock, stop, done = threading.Lock(), threading.Event(), [0]

    def job(k):
        if stop.is_set():
            return
        try:
            ev = research(v, llm, fetcher, k, by_firm[k])
        except BudgetStop as e:
            if not stop.is_set():
                log(f"STOPPED: {e}. Raise budget_usd and rerun; cached firms won't be paid for twice.")
            stop.set()
            return
        except Exception as e:  # noqa: BLE001 - one bad site must not kill the run
            ev = {"key": k, "status": "error", "error": str(e)[:200]}
        with lock:
            cache[k] = ev
            with open(cache_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")
            done[0] += 1
            if done[0] % 25 == 0 or len(todo) <= 50:
                log(f"  {done[0]}/{len(todo)} {ev.get('company', k)[:30]:30} {ev.get('status')}")

    with ThreadPoolExecutor(max(1, v.threads)) as ex:
        list(ex.map(job, todo))

    out_rows = []
    for k in keys:
        if k in cache:
            for r in by_firm[k]:
                out_rows.append({**r, **fill_row(r, cache[k], v)})
    orig = [c for c in rows[0].keys()] if rows else []
    new = OUT_COLS + [x.name for x in v.variables] + META_COLS
    slug = re.sub(r"[^a-z0-9]+", "-", v.name.lower()).strip("-")
    out_csv = out_dir / f"{slug}_vars.csv"
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=[c for c in orig if c not in new] + new, extrasaction="ignore")
        w.writeheader()
        w.writerows(out_rows)

    researched = sum(1 for k in todo if k in cache)
    cost = llm.ledger.spent() - start_spend
    log(f"\nwrote {len(out_rows)} rows -> {out_csv}")
    log("site status: " + ", ".join(f"{s} {n}" for s, n in
                                     Counter(cache[k].get("status") for k in keys if k in cache).most_common()))
    log("confidence:  " + ", ".join(f"{c} {n}" for c, n in Counter(r["confidence"] for r in out_rows).most_common()))
    if researched:
        per = cost / researched
        log(f"spend: ${cost:.2f} this run (${per:.4f}/firm). Full list of {len(by_firm)} firms ≈ "
            f"${per * len(by_firm):.2f}")
    if stop.is_set():
        log("run stopped early: firms that weren't researched are NOT in the output")
    return out_csv
