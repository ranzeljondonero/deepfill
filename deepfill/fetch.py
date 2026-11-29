"""Fetch a company's homepage plus its most useful inner pages, as plain markdown-ish text.

Strategy (learned the hard way):
1. Plain HTTP first. It's free and works for most small-business sites.
2. If the page is nearly empty (a JavaScript site), optionally render it with Cloudflare Browser Rendering.
3. Try www. and http:// variants before giving up.
4. Detect dead, parked and bot-blocked sites so we don't pay an LLM to read them.
5. Follow only nav links that match the vertical's keywords (services, sectors, locations, about...).
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

from .clean import norm

UA = {"User-Agent": "Mozilla/5.0 (compatible; DeepFill/1.0; +https://github.com/ranzeljondonero/deepfill)"}
TIMEOUT = 20
PARKED = ["domain is for sale", "buy this domain", "this domain may be for sale", "parked free", "coming soon"]
BLOCKED = ["access denied", "attention required", "verify you are human", "checking your browser", "captcha"]
SKIP = re.compile(r"\.(pdf|jpe?g|png|gif|svg|docx?|xlsx?|zip|mp4)$|/(wp-content|feed|tag|category|author|page/\d)|"
                  r"blog|news|privacy|terms|cookie|login|sign-?in|cart|checkout", re.I)


# ----------------------------------------------------------------------------- HTML -> text

class _ToText(HTMLParser):
    """Tiny HTML-to-markdown: keeps headings, paragraphs and [link text](href). Drops scripts and styles."""

    SKIP_TAGS = {"script", "style", "noscript", "svg", "iframe"}
    BLOCK = {"p", "div", "section", "li", "br", "tr", "h1", "h2", "h3", "h4", "header", "footer", "nav", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.href, self.link_text = [], 0, None, []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP_TAGS:
            self.skip += 1
        elif tag == "a":
            self.href, self.link_text = dict(attrs).get("href"), []
        elif tag in self.BLOCK:
            self.out.append("\n")
            if tag in ("h1", "h2", "h3"):
                self.out.append("#" * int(tag[1]) + " ")

    def handle_endtag(self, tag):
        if tag in self.SKIP_TAGS:
            self.skip = max(0, self.skip - 1)
        elif tag == "a" and self.href is not None:
            text = " ".join("".join(self.link_text).split())
            self.out.append(f"[{text}]({self.href})")
            self.href = None

    def handle_data(self, data):
        if self.skip:
            return
        (self.link_text if self.href is not None else self.out).append(data)


def html_to_text(html: str) -> str:
    p = _ToText()
    try:
        p.feed(html)
    except Exception:
        pass
    text = "".join(p.out)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


# ----------------------------------------------------------------------------- fetchers

class Fetcher:
    """Real web fetcher. Set CF_ACCOUNT_ID + CF_API_TOKEN to enable rendering for JavaScript-only sites."""

    def __init__(self, render: bool = True):
        self.cf_account = os.environ.get("CF_ACCOUNT_ID")
        self.cf_token = os.environ.get("CF_API_TOKEN")
        self.render = render and bool(self.cf_account and self.cf_token)

    def _get(self, url: str) -> tuple[str, str]:
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=TIMEOUT)
            return r.read(2_000_000).decode("utf-8", "replace"), r.geturl()
        except Exception:
            return "", url

    def _render(self, url: str) -> str:
        api = f"https://api.cloudflare.com/client/v4/accounts/{self.cf_account}/browser-rendering/markdown"
        req = urllib.request.Request(api, data=json.dumps({"url": url}).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {self.cf_token}",
                                              "Content-Type": "application/json"})
        try:
            body = json.loads(urllib.request.urlopen(req, timeout=60).read())
            return body.get("result") or ""
        except Exception:
            return ""

    def page(self, url: str) -> tuple[str, str]:
        """Return (text, final_url)."""
        raw, final = self._get(url)
        text = html_to_text(raw) if raw else ""
        if self.render and len(norm(text)) < 400:
            rendered = self._render(url)
            if len(norm(rendered)) > len(norm(text)):
                text = rendered
        return text, final


class FixtureFetcher:
    """Offline fetcher for the demo and tests: reads examples/sites/<domain>/<path>.html."""

    def __init__(self, root: str | Path):
        self.root = Path(root)

    def page(self, url: str) -> tuple[str, str]:
        p = urllib.parse.urlparse(url if "://" in url else "https://" + url)
        host = p.netloc.replace("www.", "")
        path = p.path.strip("/") or "index"
        f = self.root / host / f"{path}.html"
        if not f.exists():
            return "", url
        return html_to_text(f.read_text(encoding="utf-8")), f"https://{host}/{p.path.strip('/')}".rstrip("/")


# ----------------------------------------------------------------------------- site crawl

def pick_links(home: str, base: str, nav: re.Pattern, priority: list[re.Pattern], limit: int = 6) -> list[str]:
    """Same-site nav links that match the vertical's keywords, ordered by what's most useful."""
    host = urllib.parse.urlparse(base).netloc.replace("www.", "")
    seen, links = set(), []
    for text, href in re.findall(r"\[([^\]]{0,80})\]\(([^)\s]+)\)", home):
        u = urllib.parse.urljoin(base.rstrip("/") + "/", href.split("#")[0])
        p = urllib.parse.urlparse(u)
        if p.scheme not in ("http", "https") or p.netloc.replace("www.", "") != host or SKIP.search(p.path):
            continue
        key = p.path.rstrip("/").lower()
        if not key or key in seen or not (nav.search(p.path) or nav.search(text)):
            continue
        seen.add(key)
        links.append((text, f"{p.scheme}://{p.netloc}{p.path}".rstrip("/")))

    def rank(item):
        s = f"{item[0]} {item[1]}".lower()
        return next((i for i, pat in enumerate(priority) if pat.search(s)), len(priority))

    links.sort(key=rank)
    out, per_bucket = [], Counter()
    for item in links:  # at most 2 per bucket so every kind of page gets a slot
        b = rank(item)
        if per_bucket[b] >= 2:
            continue
        per_bucket[b] += 1
        out.append(item[1])
    return out[:limit]


def site_pages(fetcher, url: str, nav: re.Pattern, priority: list[re.Pattern],
               default_paths: list[str]) -> tuple[dict[str, str], str]:
    """Return ({url: text}, status) where status is ok | dead | parked | blocked."""
    root = url if url.startswith("http") else "https://" + url
    home, final = fetcher.page(root)
    if len(norm(home)) < 300:  # try www. and plain http before calling it dead
        p = urllib.parse.urlparse(root)
        for alt in (f"https://www.{p.netloc}{p.path}", root.replace("https://", "http://")):
            if "www.www." in alt:
                continue
            h2, f2 = fetcher.page(alt)
            if len(norm(h2)) > len(norm(home)):
                home, final = h2, f2
    t = norm(home)
    if len(t) < 150:
        return {root: home}, "dead"
    if any(m in t[:3000] for m in PARKED) and len(t) < 2500:
        return {root: home}, "parked"
    if any(m in t[:1500] for m in BLOCKED) and len(t) < 1500:
        return {root: home}, "blocked"

    base = final or root
    pages = {base: home}
    links = pick_links(home, base, nav, priority)
    if len(links) < 2:
        links += [f"{base.rstrip('/')}/{p}" for p in default_paths if f"{base.rstrip('/')}/{p}" not in links]
    for u in links[:6]:
        text, _ = fetcher.page(u)
        if len(norm(text)) > 200 and norm(text)[:400] != t[:400]:  # skip empty and duplicate-of-home pages
            pages[u] = text
    return pages, "ok"


def page_blob(pages: dict[str, str], max_chars: int = 22000) -> str:
    """Pack pages into one prompt-sized string. The homepage keeps its footer (that's where addresses live)."""
    out, total = [], 0
    for i, (u, text) in enumerate(pages.items()):
        text = re.sub(r"\]\([^)]*\)", "]", text)  # drop link targets, keep link text
        text = re.sub(r"\n{2,}", "\n", text)
        limit = 7000 if i == 0 else 3800
        if i == 0 and len(text) > limit:
            text = text[:limit - 1500] + "\n...\n" + text[-1500:]
        out.append(f"### PAGE {u}\n{text[:limit]}")
        total += len(out[-1])
        if total > max_chars:
            break
    return "\n\n".join(out)[:max_chars]
