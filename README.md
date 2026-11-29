![DeepFill: research every company once, fill every contact, never leave a blank. Cold email personalisation at scale. Read the website, extract human language, check every value, fall back safely. Results from the original campaign scripts: federal contracts 5,837 contacts for 2.73 dollars, commercial cleaning 3,232 contacts for 6.38 dollars in LLM and scraping costs.](assets/banner.png)

# DeepFill

**Research every company once, fill every contact, never leave a blank.**

DeepFill turns a raw lead list into cold email personalisation that reads like a human wrote it. It reads each company's own website, pulls out what the owner would actually say ("we clean medical offices around Dallas"), checks every value against spam filters and style rules, and falls back safely whenever the evidence is thin.

![tests](https://github.com/ranzeljondonero/deepfill/actions/workflows/tests.yml/badge.svg)

```
leads.csv ─► group by company ─► fetch site ─► 1 LLM call per company ─► verify quotes
          ─► code rules + spam checks ─► fallback where needed ─► vars.csv + QC report
```

## Why I built this

I was personalising cold email lists of 3,000 to 6,000 contacts for campaigns in commercial cleaning, staffing, vehicle finance and government contracting. Generic enrichment tools gave me values like `BRIGHTPATH COMMERCIAL CLEANING SERVICES, LLC` and `Greater Dallas Metropolitan Area`, which no human would ever write in an email. Worse, a company called "Capital Cleaning" would quietly put a spam-trigger word into thousands of emails.

I wrote a scraper per campaign to fix that. After writing the same engine for the fourth campaign in a row, I pulled it out into DeepFill: the engine is code, and each new vertical is just a YAML file.

## Results

The per-campaign scripts DeepFill was generalised from ran on real lists:

| Campaign | Scale | LLM + scraping cost |
|---|---|---|
| Federal contract winners | 5,837 contacts / ~3,350 companies | **$2.73** (~$0.0008 per company) |
| Commercial cleaning | 3,232 contacts / 2,258 companies, 2,895 verified send-ready | **$6.38** (~$0.003 per company) |

The cleaning list finished with zero hard QC failures across all 3,232 rows.

## What it does

- **One research pass per company.** Contacts are grouped by domain, so 3 people at the same firm cost one lookup, and they all get consistent values.
- **Reads the right pages.** The homepage plus up to 6 nav pages picked by the vertical's keywords (sectors, service areas, about). It tries `www.` and `http://` variants, detects dead, parked and bot-blocked sites, and can render JavaScript-only sites through Cloudflare Browser Rendering.
- **Evidence or it's a guess.** The LLM must quote the page text behind each value. If the quote is really on the site, it's `high` confidence. If there's a value but no verifiable quote, it's `medium`. If it fell back, it's `low`. Every row carries its evidence.
- **Code has the final word.** The model suggests values; deterministic rules strip legal suffixes, fix ALL CAPS, clean place names, enforce word limits and closed lists, and reject spam words and currency signs.
- **Every variable has a fallback.** The config refuses to load a variable without one. No `Hi ,` ever.
- **Hard spend cap.** Every call is priced into a ledger, and the run stops itself before going over budget.
- **Crash-safe and resumable.** Results are appended to a JSONL cache, so a rerun never pays for the same company twice.
- **Test, then scale.** `--limit 20`, then `--limit 300` with QC, then the full list. After each run it projects the full-list cost.
- **Automated QC gate.** Blanks, caps, suffixes, spam, currency, over-concentrated values and name leaks are all checked, plus a read-aloud sample. It exits 1 on hard failures, so you can chain stages safely.

## Try it (no API keys needed)

```bash
git clone https://github.com/ranzeljondonero/deepfill && cd deepfill
pip install -e .
python -m deepfill demo
```

The demo runs 6 fictional companies (reserved `.example` domains) through fixture websites and canned LLM answers:

```
[high  ] Bob, saw Brightpath looks after medical offices and dental practices around Dallas, so this should be relevant.
[high  ] Kevin, saw your team looks after offices and GP surgeries around Leeds, so this should be relevant.
[medium] Aisha, saw Northgate looks after warehouses and childcare centres around Western Sydney, so this should be relevant.
[low   ] Tom, saw Sparkle Office Care looks after offices and practices around Bristol, so this should be relevant.
[low   ] Sam, saw Old Mill looks after offices and practices around your area, so this should be relevant.
```

What happened there:

| Input | Output | Rule |
|---|---|---|
| `DR. ROBERT J.` + `bob.hale@…` | **Bob** | Strip titles and initials, use the nickname from the email |
| `BRIGHTPATH COMMERCIAL CLEANING SERVICES, LLC` | **Brightpath** | Legal suffix, vertical descriptors, caps |
| `Greater Dallas Metropolitan Area` | **Dallas** | Say it like a local |
| `Capital Janitorial Ltd` | **your team** | "Capital" is a spam trigger, so fall back |
| `$2M offices and private schools` | **offices and practices** | Currency sign, so fall back |
| A dead website | All fallbacks, `low` | Never pay an LLM to read nothing |
| A security firm on a cleaning list | Filled, tagged `offNiche` | You decide at QC, not the script |

## Real runs

```bash
pip install -e ".[openai]"          # or ".[anthropic]"
cp .env.example .env                 # add your key

deepfill run verticals/commercial-cleaning.yaml leads.csv --limit 20
deepfill run verticals/commercial-cleaning.yaml leads.csv --limit 300
deepfill qc  verticals/commercial-cleaning.yaml out/commercial-cleaning_vars.csv
deepfill run verticals/commercial-cleaning.yaml leads.csv          # full list, cached firms are free
```

## Add a vertical

A vertical is one YAML file. Here's the core of [`verticals/staffing.yaml`](verticals/staffing.yaml):

```yaml
name: Staffing firms
firm_description: a staffing, recruiting or executive search firm that fills jobs at other companies
variables:
  - name: placesRoles
    ask: The 1 or 2 kinds of roles they fill most, as a recruiter would say it.
    fallback: the roles you fill
    max_words: 5
  - name: town
    ask: The city or metro their main office serves, the way a local would say it.
    fallback: your area
    kind: area
read_aloud: "{firstName}, a question for someone placing {placesRoles} around {town}."
budget_usd: 10
```

## Project layout

```
deepfill/
  pipeline.py   group → research → fill → write, with threads, cache and budget stop
  fetch.py      site crawl, nav-link ranking, dead/parked/blocked detection, optional JS rendering
  llm.py        OpenAI / Anthropic / mock, priced per call into a capped ledger
  clean.py      first names, company names, places, caps and suffix rules
  spam.py       spam-trigger and currency checks, including inside CamelCase brand names
  qc.py         the QC gate and read-aloud report
verticals/      one YAML per market
examples/       fictional leads, fixture sites and mock answers for the demo
tests/          24 tests, run in CI on Python 3.10 and 3.13
```

## Part of

**[ColdStack](https://github.com/ranzeljondonero/coldstack)**: the Claude Code skills that design the variables DeepFill fills.

## License

MIT
