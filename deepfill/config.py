"""A vertical = one YAML file. Everything that changes between campaigns lives there, not in code."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

DEFAULT_COLUMNS = {"company": "Company", "url": "Company URL", "email": "Email", "first_name": "First Name",
                   "city": "City", "country": "Country"}


@dataclass
class Variable:
    name: str
    ask: str                      # what the LLM should find, in plain words
    fallback: str                 # used whenever the value is missing or fails a check. Required.
    kind: str = "text"            # text | area
    max_words: int = 5
    choices: list[str] = field(default_factory=list)   # optional closed list

    def __post_init__(self):
        if not self.fallback:
            raise ValueError(f"variable '{self.name}' has no fallback. Every variable needs one.")


@dataclass
class Vertical:
    name: str
    firm_description: str
    variables: list[Variable]
    read_aloud: str
    columns: dict = field(default_factory=lambda: dict(DEFAULT_COLUMNS))
    off_niche: str = ""
    descriptors: list[str] = field(default_factory=list)
    nav_keywords: list[str] = field(default_factory=lambda: ["servic", "about", "location", "contact"])
    link_priority: list[list[str]] = field(default_factory=list)
    default_paths: list[str] = field(default_factory=lambda: ["services", "about", "locations"])
    spam_extra: list[str] = field(default_factory=list)
    company_fallback: str = "your team"
    first_name_fallback: str = "there"
    provider: str = "openai"
    model: str = "gpt-4.1-mini"
    budget_usd: float = 10.0
    threads: int = 8

    @property
    def nav(self) -> re.Pattern:
        return re.compile("|".join(self.nav_keywords), re.I)

    @property
    def priority(self) -> list[re.Pattern]:
        return [re.compile("|".join(group), re.I) for group in self.link_priority]


def load(path: str | Path) -> Vertical:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    data["variables"] = [Variable(**v) for v in data.get("variables", [])]
    cols = dict(DEFAULT_COLUMNS)
    cols.update(data.get("columns") or {})
    data["columns"] = cols
    v = Vertical(**data)
    names = {x.name for x in v.variables} | {"firstName", "companyShort"}
    missing = set(re.findall(r"{(\w+)}", v.read_aloud)) - names
    if missing:
        raise ValueError(f"read_aloud uses unknown variables: {sorted(missing)}")
    return v
