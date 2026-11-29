import csv
import json
from pathlib import Path

import pytest

from deepfill import config, fetch, pipeline, qc
from deepfill.llm import LLM, BudgetStop, Ledger, mock_answers_from

ROOT = Path(__file__).resolve().parent.parent
EX = ROOT / "examples"
VERTICAL = ROOT / "verticals" / "commercial-cleaning.yaml"


def run_demo(tmp_path, cap=15.0):
    v = config.load(VERTICAL)
    llm = LLM("mock", "mock", Ledger(tmp_path / "cache" / "spend.json", cap), mock_answers_from(EX / "mock_llm.json"))
    out = pipeline.run(v, llm, fetch.FixtureFetcher(EX / "sites"), EX / "sample_leads.csv", tmp_path, log=lambda *_: None)
    with open(out, encoding="utf-8") as f:
        return v, out, {r["Email"]: r for r in csv.DictReader(f)}


def test_every_row_filled_and_qc_clean(tmp_path):
    v, out, rows = run_demo(tmp_path)
    assert len(rows) == 7
    for r in rows.values():
        for name in ["firstName", "companyShort"] + [x.name for x in v.variables]:
            assert r[name].strip(), f"blank {name}"
    hard, _ = qc.qc(str(out), v)
    assert hard == []


def test_rules_and_fallbacks(tmp_path):
    _, _, rows = run_demo(tmp_path)
    bob = rows["bob.hale@brightpath-cleaning.example"]
    assert (bob["firstName"], bob["companyShort"], bob["serviceArea"]) == ("Bob", "Brightpath", "Dallas")
    assert bob["confidence"] == "high"

    capital = rows["kevin@capital-janitorial.example"]
    assert capital["companyShort"] == "your team"           # spam word in the brand name
    assert "spam word capital" in capital["notes"]

    sparkle = rows["tom@sparkle-office.example"]
    assert sparkle["buildingTypes"] == "offices and practices"  # "$2M offices" -> fallback
    assert sparkle["confidence"] == "low"

    dead = rows["sam.cole@oldmill-cleaners.example"]
    assert dead["siteStatus"] == "dead" and dead["serviceArea"] == "your area" and dead["confidence"] == "low"

    northgate = rows["aisha@northgate-hygiene.example"]
    assert northgate["confidence"] == "medium"                # value with no supporting quote

    evergreen = rows["priya@evergreen-facility.example"]
    assert evergreen["offNiche"] and evergreen["serviceType"] == "security"  # tagged, still filled


def test_cache_means_no_second_research(tmp_path):
    run_demo(tmp_path)
    lines = (tmp_path / "cache" / "firms.jsonl").read_text().splitlines()
    run_demo(tmp_path)
    assert (tmp_path / "cache" / "firms.jsonl").read_text().splitlines() == lines


def test_budget_cap_stops_before_spending(tmp_path):
    ledger = Ledger(tmp_path / "spend.json", 1.0)
    ledger.charge(1.0)
    with pytest.raises(BudgetStop):
        LLM("mock", "mock", ledger).json("anything")


def test_budget_stop_leaves_unresearched_firms_out(tmp_path):
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "spend.json").write_text(json.dumps({"usd": 99}))
    _, _, rows = run_demo(tmp_path, cap=1.0)
    # dead sites never reach the LLM, so only they get through; everything else waits for a rerun
    assert set(rows) == {"sam.cole@oldmill-cleaners.example"}


def test_variable_without_fallback_is_rejected():
    with pytest.raises(ValueError, match="fallback"):
        config.Variable(name="x", ask="y", fallback="")
