"""Phase 12: report sections, independent audit, sensitivity and integrity manifest (all read-only, no model calls)."""
import csv
import json
import sys
import zipfile
from pathlib import Path

import pytest

from agent import config
from evaluation import independent_audit, report_sections, sensitivity

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def test_sections_are_replaced_in_place_and_appended_when_missing():
    text = "# Evaluation\n\n## Cases\n\n- a\n\n## Red-team\n\nold\n"
    out = report_sections.replace(text, "Red-team", "## Red-team\n\nnew\n")
    assert "new" in out and "old" not in out and out.count("## Red-team") == 1
    out = report_sections.replace(out, "Sensitivity", "## Sensitivity\n\nx\n")
    assert out.rstrip().endswith("x") and report_sections.extract(out, "Sensitivity").startswith("## Sensitivity")
    assert report_sections.extract(out, "Cases").startswith("## Cases") and "new" not in report_sections.extract(out, "Cases")


def _sample_row(case_id="case_01"):
    with open(config.DATASET / "sample_output.csv", encoding="utf-8", newline="") as f:
        return next(r for r in csv.DictReader(f) if r["case_id"] == case_id)


def _write(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def test_independent_audit_passes_a_worked_plan_and_catches_violations(tmp_path):
    req_csv = config.DATASET / "sample_marketing_requests.csv"
    good = _sample_row()
    _write(tmp_path / "good.csv", [good])
    n, checks, viol = independent_audit.audit(tmp_path / "good.csv", req_csv, config.DATASET)
    assert n == 1 and checks["budget"] == 1 and not viol
    bad = dict(good)
    allocs = json.loads(bad["allocations_json"])
    allocs[0]["allocation_usd"] = 10_000
    bad["allocations_json"] = json.dumps(allocs)
    ineligible = independent_audit.Data(config.DATASET).q(
        "case_scopes", "select scope_id from case_scopes where case_id=? and eligible=0", ("case_01",))
    if ineligible:
        allocs.append({"ad_variant_id": allocs[0]["ad_variant_id"], "scope": {"scope_id": ineligible[0]["scope_id"]},
                       "allocation_usd": 1})
        bad["allocations_json"] = json.dumps(allocs)
    bad["evidence_refs_json"] = json.dumps([{"source_id": "outcome-report_999999", "detail": "x"}])
    _write(tmp_path / "bad.csv", [bad])
    _, _, viol = independent_audit.audit(tmp_path / "bad.csv", req_csv, config.DATASET)
    kinds = {v[1] for v in viol}
    assert {"budget", "unallocated", "citations"} <= kinds
    if ineligible:
        assert "scope_eligible" in kinds


def test_independent_audit_imports_no_agent_code():
    src = Path(independent_audit.__file__).read_text(encoding="utf-8")
    assert "from agent" not in src and "import agent" not in src
    src = Path(sensitivity.__file__).read_text(encoding="utf-8")
    assert "from agent" not in src and "import agent" not in src


def _m(ad, scope, value, ok=True):
    return {"ad_variant_id": ad, "scope": {"scope_id": scope}, "primary": {"value": value},
            "secondary": {"meets_limit": ok}}


def test_sensitivity_counts_close_rivals_and_sets_ties_apart():
    alloc = [{"ad_variant_id": "a", "scope": {"scope_id": "s"}, "allocation_usd": 10}]
    elig = {"s": True}
    # cost per outcome: funded 5.0; rival 5.4 is within 10% one-sided (5.0 * 1.1 = 5.5)
    r = sensitivity.case_sensitivity("cost_per_outcome", [_m("a", "s", 5.0), _m("b", "s", 5.4)], alloc, elig)
    assert r[:3] == (1, 1, 1) and r[4] == 0
    # rival 6.0: only the two-sided move flips it (6.0 * 0.9 = 5.4 < 5.5)
    r = sensitivity.case_sensitivity("cost_per_outcome", [_m("a", "s", 5.0), _m("b", "s", 6.0)], alloc, elig)
    assert r[:3] == (1, 0, 1)
    # rival failing the secondary limit or in an ineligible scope does not count
    r = sensitivity.case_sensitivity("cost_per_outcome", [_m("a", "s", 5.0), _m("b", "s", 5.1, ok=False)], alloc, elig)
    assert r[:3] == (1, 0, 0)
    # net value (higher is better) and a tie
    r = sensitivity.case_sensitivity("net_value", [_m("a", "s", 100.0), _m("b", "s", 100.0)], alloc, elig)
    assert r[4] == 1 and r[1] == 0 and r[2] == 0


@pytest.mark.skipif(not SCRIPTS.is_dir(), reason="repo scripts/ are not shipped in code.zip")
def test_integrity_manifest_detects_any_change(tmp_path):
    sys.path.insert(0, str(SCRIPTS))
    import integrity_manifest as im
    import verify_integrity as vi
    (tmp_path / "output.csv").write_text("case_id\nc1\n", encoding="utf-8")
    (tmp_path / "dataset").mkdir()
    (tmp_path / "dataset" / "a.csv").write_text("x\n", encoding="utf-8")
    (tmp_path / "code" / "traces").mkdir(parents=True)
    (tmp_path / "code" / "traces" / "case_1.json").write_text("{}", encoding="utf-8")
    with zipfile.ZipFile(tmp_path / "code.zip", "w") as z:
        z.writestr("main.py", "print(1)\n")
        z.writestr("evaluation/integrity.json", "{}")      # the manifest's own member is left out
    manifest = im.build(tmp_path)
    assert "evaluation/integrity.json" not in manifest["code_zip_members"]
    assert vi.verify(manifest, tmp_path) == []
    (tmp_path / "output.csv").write_text("case_id\nc2\n", encoding="utf-8")
    (tmp_path / "dataset" / "b.csv").write_text("y\n", encoding="utf-8")
    probs = vi.verify(manifest, tmp_path)
    assert "output_csv: hash changed" in probs and any("b.csv not in the manifest" in p for p in probs)


@pytest.mark.skipif(not SCRIPTS.is_dir(), reason="repo scripts/ are not shipped in code.zip")
def test_integrity_ignores_line_endings_of_text_files_only(tmp_path):
    sys.path.insert(0, str(SCRIPTS))
    import integrity_manifest as im
    a, b = tmp_path / "t.json", tmp_path / "t2.json"
    a.write_bytes(b'{\n"x": 1\n}\n')
    b.write_bytes(b'{\r\n"x": 1\r\n}\r\n')
    assert im.sha256_file(a) == im.sha256_file(b)
    c, d = tmp_path / "m.mp4", tmp_path / "m2.mp4"
    c.write_bytes(b"\x00\r\n\x01")
    d.write_bytes(b"\x00\n\x01")
    assert im.sha256_file(c) != im.sha256_file(d)            # binary files stay byte-exact
    a.write_bytes(b'{\n"x": 2\n}\n')
    assert im.sha256_file(a) != im.sha256_file(b)            # a real content change is still caught
