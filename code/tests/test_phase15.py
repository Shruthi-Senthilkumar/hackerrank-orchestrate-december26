"""Phase 15 (refactor, no behaviour change): named thresholds keep their values; the report builders keep their order."""
from argparse import Namespace

from agent import config
from evaluation import main as evaluator


def test_named_thresholds_keep_the_values_the_code_used_before():
    assert (config.MONEY_EPS, config.MIN_ALLOCATION_USD, config.LITE_NEAR_TIE_REL) == (1e-9, 1, 0.10)
    assert (config.TIMESTAMP_TOLERANCE_S, config.QUOTE_TEXTS_PER_CASE, config.QUOTE_TEXT_CHARS) == (0.5, 3, 650)
    assert (config.ECHO_CHARS, config.PEER_ADS_IN_PACK, config.PEER_ADS_ON_REQUEST, config.PEER_ROWS_PER_AD) == (1500, 3, 6, 2)


def test_report_sections_come_out_in_order(tmp_path):
    out = tmp_path / "e.md"
    counts = evaluator.write_report(out, [], None, Namespace(output="output.csv", input="r.csv", judge=False))
    text = out.read_text(encoding="utf-8")
    order = ["# Evaluation", "## Summary", "Sample accuracy", "## Evaluator changes after the first full pass",
             "## WARN triage", "## Cases"]
    assert [text.index(h) for h in order] == sorted(text.index(h) for h in order)
    assert counts == {"PASS": 0, "WARN": 0, "FAIL": 0} and evaluator.EVALUATOR_CHANGES[0].startswith("These changes")
