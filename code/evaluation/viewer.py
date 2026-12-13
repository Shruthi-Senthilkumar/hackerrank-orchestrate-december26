"""Static, self-contained HTML trace viewer: request -> parsed terms -> evidence and tools -> metrics -> verifier ->
final plan, one page per case. No scripts and no external resources; every dynamic string is HTML-escaped and a
Content-Security-Policy meta tag blocks script and network access even if escaping were ever bypassed.
Usage: python code/evaluation/viewer.py [--traces DIR] [--cases a,b] [--out DIR]
"""
import argparse
import html
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent import config, tools  # noqa: E402

CSS = """
:root{--bg:#fbfaf7;--fg:#1d2327;--mut:#5a646b;--card:#fff;--line:#d9d6cf;--acc:#1f5f8b;--ok:#1a7f4b;--warn:#a15c00;--bad:#b3261e}
@media (prefers-color-scheme:dark){:root{--bg:#14181b;--fg:#e8ecee;--mut:#9aa6ad;--card:#1b2024;--line:#2f373d;--acc:#6db3e3;--ok:#53c58a;--warn:#e0a24a;--bad:#f2766d}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,Segoe UI,sans-serif}
main{max-width:1000px;margin:0 auto;padding:20px 16px 48px}h1{font-size:1.4rem;margin:0 0 4px}h2{font-size:1.1rem;margin:28px 0 8px}
.mut{color:var(--mut)}section{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 14px;margin:12px 0}
table{border-collapse:collapse;width:100%;font-size:13px;display:block;overflow-x:auto}th,td{border-bottom:1px solid var(--line);padding:4px 8px;text-align:left;vertical-align:top}
th{color:var(--mut);font-weight:600}.chip{display:inline-block;border:1px solid var(--line);border-radius:10px;padding:0 7px;margin:2px;font-size:12px}
.ok{color:var(--ok)}.warn{color:var(--warn)}.bad{color:var(--bad)}.funded td{background:rgba(31,95,139,.08)}
blockquote{margin:6px 0;padding:6px 10px;border-left:3px solid var(--line);color:var(--mut);white-space:pre-wrap}
svg{max-width:100%;height:auto}svg text{fill:var(--fg);font:12px system-ui,sans-serif}svg rect{fill:var(--card);stroke:var(--acc)}svg path{stroke:var(--mut);fill:none}
nav a{margin-right:10px;color:var(--acc)}
.card{border-left:4px solid var(--acc)}.card dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 14px;margin:0}
.card dt{color:var(--mut);font-weight:600}.card dd{margin:0}
.filters label{margin-right:12px;cursor:pointer}.filters input{margin-right:4px}
#f-all:checked~table tr{display:table-row}
#f-lite:checked~table tbody tr:not(.lite),#f-full:checked~table tbody tr:not(.full),
#f-held:checked~table tbody tr:not(.held),#f-override:checked~table tbody tr:not(.override),
#f-test:checked~table tbody tr:not(.test),#f-projected:checked~table tbody tr:not(.projected),
#f-repair:checked~table tbody tr:not(.repair){display:none}
"""


def e(x):
    """Escape for HTML after redacting anything key-like (a credential must never reach a page)."""
    return html.escape(config.redact("" if x is None else str(x)), quote=True)


def table(headers, rows, row_class=None):
    head = "".join(f"<th>{e(h)}</th>" for h in headers)
    body = ""
    for i, r in enumerate(rows):
        cls = f' class="{row_class(i)}"' if row_class and row_class(i) else ""
        body += f"<tr{cls}>" + "".join(f"<td>{e(c)}</td>" for c in r) + "</tr>"
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>" if rows else '<p class="mut">none</p>'


def chips(items):
    return "".join(f'<span class="chip">{e(i)}</span>' for i in items) or '<span class="mut">none</span>'


def iv(i):
    return f"{i['low']}-{i['high']}" if i and i.get("low") is not None else ""


def graph(trace, row, req):
    """Inline SVG: six boxes joined by arrows, each with one key number."""
    viol = len(trace.get("violations_initial", []))
    nodes = [("Request", f"{req['objective']}, ${req['budget_usd']:g}"),
             ("Parsed terms", f"{len((trace.get('parsed') or {}).get('asks_for', []))} asks"),
             ("Evidence + tools", f"{len(trace.get('evidence_ids', []))} IDs, {len(trace.get('tool_calls', []))} tool calls"),
             ("Metrics", f"{len((row or {}).get('decision_metrics_json', []))} rows"),
             ("Verifier", f"{viol} found, {len(trace.get('violations_final', []))} final"),
             ("Final plan", f"{len((row or {}).get('allocations_json', []))} allocations")]
    w, gap, x = 140, 20, 8
    parts = []
    for i, (title, sub) in enumerate(nodes):
        parts.append(f'<rect x="{x}" y="10" width="{w}" height="56" rx="6"/><text x="{x + 8}" y="32">{e(title)}</text>'
                     f'<text x="{x + 8}" y="52">{e(sub)}</text>')
        if i < len(nodes) - 1:
            parts.append(f'<path d="M{x + w} 38 L{x + w + gap} 38 M{x + w + gap - 6} 33 L{x + w + gap} 38 L{x + w + gap - 6} 43"/>')
        x += w + gap
    return f'<svg viewBox="0 0 {x} 76" role="img" aria-label="evidence flow">{"".join(parts)}</svg>'


def _rank_value(objective, m):
    """Sort key (lower is better) for a metric row under the request objective; None when it cannot be ranked."""
    v = (m.get("primary") or {}).get("value")
    if v is None:
        return None
    return v if objective == "cost_per_outcome" else -v


def decision_card(trace, row, req):
    """Why this allocation, the alternatives, the margin to the next best, the flip threshold, risks and sources:
    built only from the trace (code-computed metrics, suggestion, change facts, notes)."""
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]): a["allocation_usd"] for a in row.get("allocations_json", [])}
    metrics = row.get("decision_metrics_json", [])
    sug = {(s["ad_variant_id"], s["scope_id"]): s["allocation_usd"] for s in trace.get("suggested_allocations", [])}
    why = []
    for (ad, sid), usd in funded.items():
        m = next((x for x in metrics if (x["ad_variant_id"], x["scope"]["scope_id"]) == (ad, sid)), None)
        if m:
            why.append(f"{ad}@{sid}: ${usd}; {m['primary']['name']} {m['primary']['value']} ({m['primary']['status']}); "
                       f"{m['secondary']['name']} {m['secondary']['value']}% vs {m['secondary'].get('operator')} "
                       f"{m['secondary'].get('limit')}% (meets: {m['secondary'].get('meets_limit')})")
    source = ("code suggestion, unchanged" if sug == {k: float(v) for k, v in funded.items()} else
              "model override of the code suggestion" if funded or sug else "no fundable row")
    override = (trace.get("raw_plan") or {}).get("override_reason")
    passing = [m for m in metrics if m["secondary"].get("meets_limit") is True
               and (m["ad_variant_id"], m["scope"]["scope_id"]) not in funded
               and _rank_value(req["objective"], m) is not None]
    passing.sort(key=lambda m: _rank_value(req["objective"], m))
    alts = [f"{m['ad_variant_id']}@{m['scope']['scope_id']}: {m['primary']['value']} ({m['primary']['status']}), "
            f"{m['secondary']['value']}%" for m in passing[:3]]
    flips = trace.get("flip_thresholds", [])
    shift = next((f for f in flips if f.get("kind") == "primary_shift"), None)
    margin = (f"{shift['row']} at {shift['current']} vs runner-up {shift['runner_up']} at {shift['threshold']}"
              if shift else "no runner-up passes the limit")
    risks = [f["text"] for f in flips if f.get("kind") != "primary_shift"] + list(trace.get("risk_notes", []))
    srcs = [r["source_id"] for r in row.get("evidence_refs_json", [])]
    items = [("Decision", f"${sum(funded.values()):g} allocated, ${row.get('unallocated_budget_usd')} unallocated of "
                          f"${req['budget_usd']:g} (path: {trace.get('path')})"),
             ("Why this allocation", "<br>".join(e(w) for w in why) or e("nothing funded")),
             ("Source of the allocation", e(source) + (f"<br>{e(override)}" if override else "")),
             ("Alternatives passing the limit", "<br>".join(e(a) for a in alts) or e("none")),
             ("Margin to next best", e(margin)),
             ("What would flip it", e(shift["text"]) if shift else e("n/a")),
             ("Risks", "<br>".join(e(r) for r in risks[:4]) or e("none recorded")),
             ("Sources", chips(srcs[:14]) + (e(f" +{len(srcs) - 14} more") if len(srcs) > 14 else ""))]
    return ('<section class="card" id="card"><h2>Decision card</h2><dl>'
            + "".join(f"<dt>{e(k)}</dt><dd>{v}</dd>" for k, v in items) + "</dl></section>")


def render_index(traces):
    """index.html: one row per case with CSS-only filters (no script; the page CSP allows none)."""
    rows = []
    for t in traces:
        row = t.get("final_row") or {}
        allocs = row.get("allocations_json", [])
        sug = {(s["ad_variant_id"], s["scope_id"]) for s in t.get("suggested_allocations", [])}
        fin = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in allocs}
        tags = [t.get("path", "")]
        if not allocs:
            tags.append("held")
        if sug != fin:
            tags.append("override")
        if any(c.get("status") == "proposed" for c in row.get("comparisons_json", [])):
            tags.append("test")
        if any((m.get("primary") or {}).get("status") == "projected" for m in row.get("decision_metrics_json", [])):
            tags.append("projected")
        if t.get("repair_used"):
            tags.append("repair")
        rows.append((t["case_id"], " ".join(tags), sum(a["allocation_usd"] for a in allocs), row.get("unallocated_budget_usd"),
                     len(allocs), ", ".join(x for x in tags if x)))
    filt = [("all", "all"), ("lite", "lite path"), ("full", "full path"), ("held", "nothing funded"),
            ("override", "override"), ("test", "proposed test"), ("projected", "projected"), ("repair", "repair turn")]
    radios = "".join(f'<input type="radio" name="f" id="f-{k}"{" checked" if k == "all" else ""}>'
                     f'<label for="f-{k}">{e(v)}</label>' for k, v in filt)
    body = "".join(f'<tr class="{e(cls)}"><td><a href="{e(cid)}.html">{e(cid)}</a></td><td>{e(f"{spent:g}")}</td>'
                   f"<td>{e(un)}</td><td>{e(n)}</td><td>{e(tags)}</td></tr>" for cid, cls, spent, un, n, tags in rows)
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
            f'<title>Trace index</title><style>{CSS}</style></head><body><main><h1>Trace index</h1>'
            f'<p class="mut">{len(rows)} cases. Filters use CSS only (no script).</p>'
            f'<section class="filters">{radios}<table><thead><tr><th>case</th><th>allocated</th><th>unallocated</th>'
            f'<th>rows funded</th><th>tags</th></tr></thead><tbody>{body}</tbody></table></section></main></body></html>')


def render(trace, row=None):
    """Return the page HTML for one trace (row defaults to the trace's final_row)."""
    row = row or trace.get("final_row") or {}
    cid = trace["case_id"]
    req = tools.get_request(cid)
    parsed = trace.get("parsed") or {}
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in row.get("allocations_json", [])}
    metric_rows = row.get("decision_metrics_json", [])
    out = [f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
           f'<meta name="viewport" content="width=device-width,initial-scale=1">'
           f'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
           f'<title>Trace {e(cid)}</title><style>{CSS}</style></head><body><main>',
           f'<h1>{e(cid)} <span class="mut">trace viewer</span></h1>',
           f'<p class="mut">run {e(trace.get("run_id", "?"))}, path {e(trace.get("path", "?"))}, '
           f'{e(trace.get("seconds", "?"))} s, tokens {e(trace.get("tokens", {}))}</p>', decision_card(trace, row, req),
           graph(trace, row, req),
           '<nav><a href="#s1">Request</a><a href="#s2">Parsed</a><a href="#s3">Evidence</a><a href="#s4">Metrics</a>'
           '<a href="#s5">Verifier</a><a href="#s6">Plan</a></nav>']
    out.append('<section id="s1"><h2>1. Request</h2>' + table(["field", "value"], [
        ["objective", req["objective"]], ["success event", req["success_event"]], ["budget (USD)", req["budget_usd"]],
        ["secondary limit", f"{req['secondary_metric']} {req['secondary_operator']} {req['secondary_limit_pct']}%"],
        ["as_of (evidence cutoff)", req["as_of"]], ["decision deadline", req["decision_deadline"]]])
               + '<p class="mut">Question (untrusted text, shown as data):</p><blockquote>' + e(req["question"]) + "</blockquote></section>")
    shown = [[k, json.dumps(v)] for k, v in parsed.items() if v not in (None, [], "")]
    out.append('<section id="s2"><h2>2. Parsed terms</h2>' + table(["field", "value"], shown)
               + f'<p class="mut">Parser drops: {e("; ".join(trace.get("parser_drops", [])) or "none")}'
               + (f"; asks declared by the planner: {e(parsed.get('asks_for'))}" if trace.get("asks_declared_by_planner") else "")
               + "</p></section>")
    calls = [[c.get("purpose"), f"{c.get('provider', '')}:{c.get('model', '')}", c.get("input_tokens"), c.get("output_tokens"),
              "hit" if c.get("cache_hit") else "", "fallback" if c.get("fallback_used") else "", c.get("cost_usd")]
             for c in trace.get("calls", [])]
    out.append('<section id="s3"><h2>3. Evidence and tools</h2>'
               f'<p>Evidence pack {e(trace.get("pack_tokens"))} tokens (model view {e(trace.get("model_view_tokens"))}); '
               f'sections {e(trace.get("pack_sections"))}.</p><p>Source IDs available to the plan:</p>'
               + chips(trace.get("evidence_ids", [])) + "<h2>Tool calls</h2>"
               + table(["tool", "args", "error"], [[t["tool"], json.dumps(t.get("args")), t.get("error")] for t in trace.get("tool_calls", [])])
               + "<h2>Model calls</h2>" + table(["purpose", "model", "in", "out", "cache", "fallback", "USD"], calls) + "</section>")
    mrows = [[m["ad_variant_id"], m["scope"]["scope_id"], "funded" if (m["ad_variant_id"], m["scope"]["scope_id"]) in funded else "",
              m["spend_usd"], m["qualifying_outcomes"], f"{m['primary']['value']} ({m['primary']['status']})",
              iv((m.get("interval") or {}).get("primary")), f"{m['secondary']['value']} ({m['secondary']['status']})",
              iv((m.get("interval") or {}).get("secondary")), m["secondary"].get("meets_limit")] for m in metric_rows]
    out.append('<section id="s4"><h2>4. Metrics (code-computed; 95% intervals)</h2>'
               + table(["ad", "scope", "", "spend", "outcomes", "primary", "primary 95%", "secondary %", "secondary 95%", "meets limit"],
                       mrows, lambda i: "funded" if mrows[i][2] else "")
               + "<h2>What would change the plan</h2>" + table(["kind", "fact"], [[f["kind"], f["text"]] for f in trace.get("flip_thresholds", [])])
               + "<h2>Uncertainty notes</h2>" + table(["note"], [[n] for n in trace.get("risk_notes", [])]) + "</section>")
    vrows = lambda key: [[v["rule"], v["item"], v["message"]] for v in trace.get(key, [])]   # noqa: E731
    out.append('<section id="s5"><h2>5. Verifier</h2>'
               f'<p>Repair turn used: <b>{e(trace.get("repair_used"))}</b>; fallback: <b>{e(trace.get("fallback_used"))}</b>; '
               f'template test: <b>{e(trace.get("template_test_used"))}</b>.</p>'
               "<h2>Violations found</h2>" + table(["rule", "item", "message"], vrows("violations_initial"))
               + "<h2>After repair</h2>" + table(["rule", "item", "message"], vrows("violations_after_repair"))
               + "<h2>Final</h2>" + table(["rule", "item", "message"], vrows("violations_final"))
               + "<h2>Citations dropped</h2>" + table(["source", "where", "reason"],
                                                     [[d["source_id"], d["where"], d["reason"]] for d in trace.get("citations_dropped", [])])
               + "<h2>Notes</h2>" + table(["note"], [[n] for n in trace.get("notes", [])]) + "</section>")
    comps = [[c.get("status"), c.get("comparison_id"), "; ".join(c.get("arms", [])), c.get("finding") or c.get("decision_rule"),
              {k: c[k] for k in c if k in ("estimated_cost_usd", "available_for_test_usd", "fits_budget", "fits_deadline",
                                           "result_ready_on", "sample_size_per_arm", "powered")}] for c in row.get("comparisons_json", [])]
    out.append('<section id="s6"><h2>6. Final plan</h2>'
               + table(["ad", "scope", "USD"], [[a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"]] for a in row.get("allocations_json", [])])
               + f'<p>Unallocated: <b>${e(row.get("unallocated_budget_usd"))}</b></p>'
               + "<h2>Creative recommendations</h2>" + table(["ad", "element", "change", "reference", "source"],
                   [[c.get("ad_variant_id"), c.get("element"), c.get("proposed_change"), c.get("reference"), c.get("source_id")]
                    for c in row.get("creative_recommendations_json", [])])
               + "<h2>Comparisons</h2>" + table(["status", "id", "arms", "finding / decision rule", "feasibility"], comps)
               + "<h2>Rationale</h2><blockquote>" + e(row.get("rationale")) + "</blockquote><h2>Evidence refs</h2>"
               + table(["source", "detail"], [[r["source_id"], r["detail"]] for r in row.get("evidence_refs_json", [])]) + "</section>")
    out.append("</main></body></html>")
    return "".join(out)


def render_all(traces_dir, out_dir, only=None):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    n, shown = 0, []
    for p in sorted(Path(traces_dir).glob("case_*.json")):
        trace = json.loads(p.read_text(encoding="utf-8"))
        if only and trace["case_id"] not in only or not trace.get("final_row"):
            continue
        (out_dir / f"{trace['case_id']}.html").write_text(render(trace), encoding="utf-8", newline=chr(10))
        shown.append(trace)
        n += 1
    if not only:
        (out_dir / "index.html").write_text(render_index(shown), encoding="utf-8", newline=chr(10))
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--traces", default=str(config.TRACES_DIR))
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "viewer"))
    ap.add_argument("--cases", help="comma-separated case ids (default: every trace with a final row)")
    a = ap.parse_args(argv)
    n = render_all(a.traces, a.out, set(a.cases.split(",")) if a.cases else None)
    print(f"{n} page(s) -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
