"""DeepFill command line.

    python -m deepfill demo                                   # offline demo, no API keys
    python -m deepfill run verticals/staffing.yaml leads.csv --limit 20
    python -m deepfill qc  verticals/staffing.yaml out/staffing_vars.csv
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import config, fetch, pipeline, qc
from .llm import LLM, Ledger, mock_answers_from

ROOT = Path(__file__).resolve().parent.parent


def _run(args) -> Path:
    v = config.load(args.vertical)
    if args.budget is not None:
        v.budget_usd = args.budget
    out = Path(args.out)
    ledger = Ledger(out / "cache" / "spend.json", v.budget_usd)
    if args.mock:
        llm = LLM("mock", "mock", ledger, mock_answers_from(args.mock))
        fetcher = fetch.FixtureFetcher(args.sites)
    else:
        llm = LLM(v.provider, v.model, ledger)
        fetcher = fetch.Fetcher()
    return pipeline.run(v, llm, fetcher, args.input, out, limit=args.limit)


def _qc(vertical: str, path: str) -> int:
    hard, report = qc.qc(path, config.load(vertical))
    print(report)
    Path(path).with_name(Path(path).stem + "_qc.txt").write_text(report, encoding="utf-8")
    return 1 if hard else 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="deepfill", description="Personalisation variables for cold email, at scale.")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="research companies and fill variables")
    r.add_argument("vertical", help="path to a vertical YAML")
    r.add_argument("input", help="leads CSV")
    r.add_argument("--out", default="out")
    r.add_argument("--limit", type=int, help="first N companies only (test with 20, then 300)")
    r.add_argument("--budget", type=float, help="override the vertical's USD cap")
    r.add_argument("--mock", help="mock LLM answers JSON (offline)")
    r.add_argument("--sites", default=str(ROOT / "examples" / "sites"), help="fixture sites for --mock")

    q = sub.add_parser("qc", help="check a filled file; exits 1 on hard failures")
    q.add_argument("vertical")
    q.add_argument("file")

    sub.add_parser("demo", help="run the offline demo end to end")

    args = p.parse_args(argv)
    if args.cmd == "run":
        _run(args)
        return 0
    if args.cmd == "qc":
        return _qc(args.vertical, args.file)

    ex = ROOT / "examples"
    vertical = str(ROOT / "verticals" / "commercial-cleaning.yaml")
    demo = argparse.Namespace(vertical=vertical, input=str(ex / "sample_leads.csv"), out=str(ROOT / "out" / "demo"),
                              limit=None, budget=None, mock=str(ex / "mock_llm.json"), sites=str(ex / "sites"))
    print("DeepFill demo: 6 fictional companies, offline (fixture sites + mock LLM)\n")
    out_csv = _run(demo)
    print()
    return _qc(vertical, str(out_csv))


if __name__ == "__main__":
    sys.exit(main())
