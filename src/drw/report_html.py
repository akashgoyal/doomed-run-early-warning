"""Render one analysed run as a self-contained HTML page: the input as it was read, the parsed
steps, and each waste finding with the earlier step that makes it waste.

    from drw.analyze import analyze_file
    from drw.report_html import render_run
    r = analyze_file("run.traj.json", keep_text=True)[0]
    open("run.html", "w").write(render_run(r))

or from the command line: drw-waste run.traj.json --html
"""
from __future__ import annotations

import html
import json

from drw.analyze import COUNTED, RULE_TEXT

COLORS = {"format_error": "#b45309", "exact_repeat": "#7c3aed", "repeated_error": "#be185d",
          "redundant_view": "#2563eb", "timeout": "#0f766e"}
LABEL = {"format_error": "format error", "exact_repeat": "exact repeat", "repeated_error": "repeated error",
         "redundant_view": "redundant view", "timeout": "timeout"}


def _e(x) -> str:
    return html.escape(str(x), quote=True)


def _clip(t: str, n: int) -> str:
    t = t or ""
    return t if len(t) <= n else t[:n] + f"\n[... {len(t) - n:,} more characters ...]"


def _input_excerpt(raw, fmt: str) -> str:
    """The first few records of the input, as they appear in the file (long strings clipped)."""
    def clip(o, n=600):
        if isinstance(o, str):
            return o if len(o) <= n else o[:n] + f" [... {len(o) - n:,} chars]"
        if isinstance(o, list):
            return [clip(v, n) for v in o[:6]] + ([f"[... {len(o) - 6} more]"] if len(o) > 6 else [])
        if isinstance(o, dict):
            return {k: clip(v, n) for k, v in o.items()}
        return o
    if isinstance(raw, list):
        part = raw[:5]
    elif fmt == "mini":
        msgs = raw.get("messages") or raw.get("history") or raw.get("trajectory") or []
        part = {"messages": msgs[1:6], "...": f"{max(len(msgs) - 6, 0)} more messages"}
    elif isinstance(raw, dict) and isinstance(raw.get("steps"), list):
        part = {k: v for k, v in raw.items() if k != "steps"}
        part = {**{k: v for k, v in list(part.items())[:4]}, "steps": raw["steps"][:4],
                "...": f"{max(len(raw['steps']) - 4, 0)} more steps"}
    else:
        part = raw
    return json.dumps(clip(part), indent=2, ensure_ascii=False)


CSS = """
:root{--bg:#fafaf9;--card:#fff;--ink:#1c1917;--muted:#57534e;--line:#e7e5e4;--code:#f5f5f4;--ok:#d6d3d1}
@media (prefers-color-scheme:dark){:root{--bg:#1c1917;--card:#262321;--ink:#f5f5f4;--muted:#a8a29e;--line:#3f3a36;--code:#1f1c1a;--ok:#57534e}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:1080px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:32px 0 10px}.muted{color:var(--muted)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:18px 0}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.tile b{display:block;font-size:24px;font-variant-numeric:tabular-nums}.tile span{color:var(--muted);font-size:12px}
.strip{display:flex;gap:2px;flex-wrap:wrap;margin:8px 0 6px}
.strip a{display:block;width:22px;height:30px;border-radius:4px;background:var(--ok);color:#fff;font-size:10px;text-align:center;line-height:30px;text-decoration:none}
.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--muted)}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;vertical-align:-1px}
pre{background:var(--code);border:1px solid var(--line);border-radius:8px;padding:10px 12px;overflow:auto;max-height:340px;margin:6px 0;font:12px/1.45 ui-monospace,SFMono-Regular,Menlo,monospace;white-space:pre-wrap;word-break:break-word}
details>summary{cursor:pointer;color:var(--muted);font-size:12px}
.step{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--ok);border-radius:10px;padding:10px 14px;margin:10px 0;scroll-margin-top:14px}
.step:target{outline:2px solid var(--muted)}
.head{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}.idx{font-weight:600;font-variant-numeric:tabular-nums}
.kind{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
.badge{white-space:nowrap;font-size:12px;font-weight:600;color:#fff;border-radius:999px;padding:1px 9px}
.why{margin:6px 0 2px;font-size:13px}.why a{color:inherit}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:14px}@media (max-width:820px){.cols{grid-template-columns:1fr}}
table{border-collapse:collapse;font-size:13px}td,th{padding:4px 10px;border-bottom:1px solid var(--line);text-align:left}
"""


def render_run(result: dict, title: str | None = None) -> str:
    """HTML for one analyze_steps/analyze_file result produced with keep_text=True."""
    sm, steps = result["summary"], result["steps"]
    fmt, src = result.get("format", "?"), result.get("source", "")
    outcome = {True: "resolved", False: "not resolved", None: "unknown"}[sm.get("resolved")]
    by = [(k, sm[f"n_{k}"]) for k in COUNTED if sm[f"n_{k}"]]
    out = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
           f"<title>{_e(title or 'Waste report: ' + str(sm['run_id']))}</title><style>{CSS}</style></head><body><main>"]
    out.append(f"<h1>Waste report: {_e(sm['run_id'])}</h1>"
               f"<div class='muted'>{_e(result.get('benchmark', ''))} input format <b>{_e(fmt)}</b>"
               f"{' · ' + _e(src) if src else ''} · outcome: <b>{outcome}</b></div>")
    tiles = [(sm["n_steps"], "steps parsed"), (sm["n_wasted"], "wasted steps"),
             (f"{100 * sm['waste_rate']:.0f}%", "waste rate"),
             (f"{100 * sm['wasted_output_share']:.1f}%", "of tool output from wasted steps")]
    if sm.get("wasted_cost_share") is not None:
        tiles.append((f"{100 * sm['wasted_cost_share']:.1f}%", "of estimated model cost (prompt + 4x output size per call)"))
    out.append("<div class='tiles'>" + "".join(f"<div class='tile'><b>{_e(v)}</b><span>{_e(t)}</span></div>" for v, t in tiles) + "</div>")

    out.append("<h2>Run timeline</h2><div class='muted' style='font-size:12px'>One box per step; colored boxes are wasted. Click a box to jump to it.</div><div class='strip'>")
    for s in steps:
        c = COLORS.get(s["rule"])
        tip = f"step {s['step']}: {s['kind']}" + (f", {LABEL[s['rule']]}" if c else "")
        out.append(f"<a href='#s{s['step']}' title='{_e(tip)}'{f' style=background:{c}' if c else ''}>{s['step']}</a>")
    out.append("</div><div class='legend'><span><i style='background:var(--ok)'></i>not wasted</span>"
               + "".join(f"<span><i style='background:{COLORS[k]}'></i>{LABEL[k]} ({n})</span>" for k, n in by) + "</div>")

    out.append("<h2>Findings</h2>")
    if by:
        out.append("<table><tr><th>Step</th><th>Rule</th><th>Why it is waste</th></tr>")
        for s in steps:
            if s["wasted"]:
                out.append(f"<tr><td><a href='#s{s['step']}'>{s['step']}</a></td><td><span class='badge' style='background:{COLORS[s['rule']]}'>"
                           f"{LABEL[s['rule']]}</span></td><td>{_e(s['why'])}</td></tr>")
        out.append("</table>")
    else:
        out.append("<p>No step matched a waste rule.</p>")
    out.append("<details style='margin-top:10px'><summary>What each rule means</summary><table>"
               + "".join(f"<tr><td>{LABEL[k]}</td><td>{_e(RULE_TEXT[k])}</td></tr>" for k in COUNTED) + "</table></details>")

    if "raw" in result:
        out.append("<h2>Input (as read from the file)</h2><div class='muted' style='font-size:12px'>The first records of the "
                   "trajectory, long strings clipped. The parser turns each executed action into one step: the command, its output and exit code.</div>")
        out.append(f"<pre>{_e(_input_excerpt(result['raw'], fmt))}</pre>")

    out.append("<h2>Parsed steps and detector output</h2>")
    for s in steps:
        c = COLORS.get(s["rule"])
        rc = s.get("returncode")
        out.append(f"<div class='step' id='s{s['step']}'{f' style=border-left-color:{c}' if c else ''}><div class='head'>"
                   f"<span class='idx'>Step {s['step']}</span><span class='kind'>{_e(s['kind'])}</span>"
                   f"<span class='muted' style='font-size:12px'>exit code {'n/a' if rc is None else _e(rc)} · {s['output_chars']:,} output chars</span>")
        if c:
            out.append(f"<span class='badge' style='background:{c}'>{LABEL[s['rule']]}</span>")
        elif s.get("rerun_unchanged"):
            out.append("<span class='muted' style='font-size:12px'>re-run with no change (hint only, not counted)</span>")
        out.append("</div>")
        if c:
            why = _e(s["why"])
            for j in (s.get("evidence_steps") or "").split():
                why = why.replace(f"step {j}", f"<a href='#s{j}'>step {j}</a>", 1)
            out.append(f"<div class='why'>{why}</div>")
        cmd = s.get("cmd") or ""
        out.append(f"<pre>{_e(_clip(cmd, 1500)) if cmd else '<span class=muted>(no command: the reply could not be run)</span>'}</pre>")
        if s.get("output"):
            out.append(f"<details{' open' if c else ''}><summary>output</summary><pre>{_e(_clip(s['output'], 3000))}</pre></details>")
        out.append("</div>")
    out.append("<p class='muted' style='font-size:12px;margin-top:30px'>Rules: v2 final (held-out precision 0.91, recall about 0.3), "
               "src/drw/waste.py. Waste rate measures cost; it does not predict whether a run fails.</p></main></body></html>")
    return "".join(out)
