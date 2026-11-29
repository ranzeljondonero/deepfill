"""Code rules that turn scraped or listed values into something a person would say out loud.

Everything here is deterministic: the LLM proposes values, these functions make them safe.
"""
from __future__ import annotations

import re
import unicodedata

# ----------------------------------------------------------------------------- first names

NICKNAMES = {
    "robert": {"bob", "rob", "bobby", "robbie"}, "william": {"bill", "will", "billy", "liam"},
    "richard": {"rick", "rich", "ricky"}, "james": {"jim", "jimmy", "jamie"},
    "michael": {"mike", "mick", "mikey"}, "thomas": {"tom", "tommy"}, "joseph": {"joe", "joey"},
    "charles": {"charlie", "chuck"}, "christopher": {"chris"}, "daniel": {"dan", "danny"},
    "matthew": {"matt"}, "anthony": {"tony"}, "steven": {"steve"}, "stephen": {"steve"},
    "andrew": {"andy", "drew"}, "edward": {"ed", "eddie", "ted"}, "timothy": {"tim"},
    "jonathan": {"jon"}, "nicholas": {"nick"}, "benjamin": {"ben"}, "samuel": {"sam"},
    "alexander": {"alex"}, "elizabeth": {"liz", "beth"}, "jennifer": {"jen", "jenny"},
    "katherine": {"kate", "kathy", "katie"}, "catherine": {"cathy", "kate"},
    "margaret": {"maggie", "meg"}, "rebecca": {"becky"}, "victoria": {"vicky", "tori"},
    "samantha": {"sam"}, "joshua": {"josh"}, "zachary": {"zach"}, "patricia": {"pat", "trish"},
}
_TITLE = re.compile(r"^(dr|mr|mrs|ms|miss|prof|sir|rev)\.?$", re.I)
_SUFFIX = re.compile(r"^(jr|sr|ii|iii|iv|phd|mba|cpa)\.?$", re.I)


def first_name(raw: str, email: str = "") -> str:
    """'DR. ROBERT J.' + bob.smith@x.com -> 'Bob'. Returns '' when nothing usable is left."""
    raw = (raw or "").strip()
    quoted = re.search(r"[(\"“']([A-Za-zÀ-ž'\-]{2,})[)\"”']", raw)  # Robert "Bobby" Smith
    if quoted:
        return quoted.group(1).capitalize()
    toks = [t.strip(",") for t in raw.split() if t.strip(",")]
    toks = [t for t in toks if not _TITLE.match(t) and not _SUFFIX.match(t) and not re.fullmatch(r"[A-Za-z]\.?", t)]
    if not toks:
        return ""
    name = toks[0].lower()
    local = (email or "").split("@")[0].lower()
    email_tok = re.split(r"[._\-]", local)[0] if local else ""
    if email_tok and email_tok != name and email_tok in NICKNAMES.get(name, set()):
        name = email_tok  # they sign off as Bob, so call them Bob
    return "-".join(p.capitalize() for p in name.split("-"))


# ----------------------------------------------------------------------------- company names

LEGAL_SUFFIX = re.compile(
    r"[\s,]*\b(inc|incorporated|llc|l\.l\.c|ltd|limited|pty|corp|corporation|plc|lp|llp|gmbh|oy|ab|as|sa|bv|"
    r"holdings|group|co)\.?$", re.I)


def fix_caps(s: str) -> str:
    """SERVPRO -> Servpro, but keep short acronyms like 'ABC' or 'NW'."""
    return re.sub(r"\b[A-Z]{4,}\b", lambda m: m.group(0).capitalize(), s)


def company_short(name: str, descriptors: list[str] | None = None, max_words: int = 3) -> str:
    """'THE ACME CLEANING SERVICES, LLC' -> 'Acme'. Descriptors are vertical words to trim from the end."""
    s = unicodedata.normalize("NFKC", name or "")
    s = re.sub(r"[®™©]", "", s).strip()
    s = re.split(r"\s+[|–—]\s+|\s+-\s+|,", s)[0].strip()  # drop taglines after a dash / pipe / comma
    s = re.sub(r"\.(com|co\.uk|com\.au|ca|net|org|io|co)$", "", s, flags=re.I)
    for _ in range(3):
        s = re.sub(r"^the\s+", "", LEGAL_SUFFIX.sub("", s).strip(" ,.&"), flags=re.I)
    if descriptors:
        pattern = re.compile(r"\s+(" + "|".join(re.escape(d) for d in sorted(descriptors, key=len, reverse=True)) + r")$",
                             re.I)
        m = pattern.search(s)
        if m and s[:m.start()].strip():
            s = s[:m.start()].strip(" ,.&")
            s = LEGAL_SUFFIX.sub("", s).strip(" ,.&")
    s = fix_caps(s)
    words = s.split()
    if len(words) > max_words:
        s = " ".join(words[:max_words])
    return s.strip()


# ----------------------------------------------------------------------------- places

_AREA_JUNK = re.compile(r"\b(greater|metropolitan|metro area|county of|suite|street|road|po box)\b|\d{4,}", re.I)


def clean_area(value: str) -> str:
    """'Greater Dallas Metropolitan Area' -> 'Dallas'. Returns '' if it still looks like an address."""
    s = (value or "").strip(" ,.")
    s = re.sub(r"^(the\s+)?greater\s+", "", s, flags=re.I)
    s = re.sub(r"\s+(metropolitan|metro)(\s+area)?$", "", s, flags=re.I)
    s = re.sub(r"\s+area$", "", s, flags=re.I)
    s = s.split(",")[0].strip()
    if not s or _AREA_JUNK.search(s):
        return ""
    return fix_caps(s)


# ----------------------------------------------------------------------------- generic checks

def shouty(value: str) -> list[str]:
    """Words in ALL CAPS longer than 3 letters (short acronyms are fine)."""
    return [w for w in re.findall(r"[A-Za-z]+", value or "") if w.isupper() and len(w) > 3]


def has_legal_suffix(value: str) -> bool:
    return bool(LEGAL_SUFFIX.search((value or "").strip()))


def non_ascii(value: str) -> bool:
    return any(ord(c) > 127 and not unicodedata.category(c).startswith("L") for c in value or "")


def norm(text: str) -> str:
    """Lowercase, single-spaced text for 'is this quote really on the page?' checks."""
    text = unicodedata.normalize("NFKC", text or "").lower()
    text = re.sub(r"[*_`#>\[\]]", " ", text)
    return re.sub(r"\s+", " ", text).strip()
