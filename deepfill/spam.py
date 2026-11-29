"""Spam-trigger checks for values that end up inside a cold email.

The danger isn't the copy you wrote, it's the variables: a company called "Capital Cleaning",
a town called "Gold Coast", a service called "Free Estimates". This module finds those.
"""
from __future__ import annotations

import re

# A practical starter list. Extend it per vertical in the YAML config (`spam_extra`).
SPAM_WORDS = {
    "free", "guarantee", "guaranteed", "cash", "discount", "urgent", "winner", "winning", "prize", "bonus",
    "cheap", "bargain", "click", "subscribe", "unsubscribe", "offer", "deal", "deals", "sale", "save", "savings",
    "credit", "loan", "loans", "debt", "mortgage", "refinance", "investment", "profit", "profits", "income",
    "earn", "money", "capital", "gold", "million", "billion", "lottery", "casino", "viagra", "pharmacy",
    "amazing", "incredible", "unbelievable", "fantastic", "instant", "immediately", "limited", "expire",
    "expires", "exclusive", "promo", "promotion", "coupon", "rebate", "refund", "gift", "trial", "vip",
    "act", "action", "now", "today", "solutions", "all", "only", "new", "cost", "price", "quote",
}

_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")
_CURRENCY = re.compile(r"[$£€¥]")


def _is_spam(word: str, extra: set[str]) -> bool:
    w = word.lower().strip("'")
    if not w:
        return False
    words = SPAM_WORDS | extra
    return w in words or (w.endswith("s") and w[:-1] in words)


def spam_hits(value: str, extra: set[str] | None = None) -> list[str]:
    """Spam words in a value: whole words, plurals and CamelCase parts ('CashFlowPros' -> cash)."""
    extra = {e.lower() for e in (extra or set())}
    hits = set()
    for tok in re.split(r"[\s/&,\-|.()]+", value or ""):
        for part in [tok] + _CAMEL.split(tok):
            if _is_spam(part, extra):
                hits.add(part.lower())
    return sorted(hits)


def has_currency(value: str) -> bool:
    """'$1.2M' trips filters; write 'a 1.2M job' instead."""
    return bool(_CURRENCY.search(value or ""))
