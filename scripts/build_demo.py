"""Build docs/index.html from the routing contracts and the saved test runs.

    python scripts/build_demo.py [--final v3] [--first v1] [--fix v2]
then: python ../build-standards/templates/demo_chrome.py docs/index.html --repo ivr-to-agent
"""
import argparse, html, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ivr2agent.flows import load_all

REPO = "ivr-to-agent"
NAMES = {"medical": "Medical group", "airline": "Airline", "lending": "Lender",
         "service_desk": "Field service desk", "bank_id": "Bank ID check"}
ENDING = {"transfer_to_queue": "transfers", "message_and_hang_up": "hangs up"}
E = html.escape


def load_run(label):
    p = ROOT / "out" / "runs" / f"{label}.json"
    return json.loads(p.read_text()) if p.exists() else None


def cases_by_flow(run):
    return {f["id"]: {c["id"]: c for c in f["cases"]} for f in (run or {"flows": []})["flows"]}


def expect_text(e, names):
    if e.get("no_route"):
        return "No transfer; say what the line covers, end the call"
    s = names.get(e["destination"], e["destination"])
    if e.get("reference_type"):
        s += f", with the caller's {e['reference_type'].replace('_id', ' ID')}"
    return s


def human_case(c):
    if c["kind"] == "off_menu":
        return "Caller with a need no option covers"
    if c["kind"] == "system_outcome":
        return "Identity check returns " + ("complete" if "not" not in c["id"] else "pending")
    if c["expect"].get("reference_type"):
        return "Caller gives a " + c["expect"]["reference_type"].replace("_id", " ID").replace("_", " ")
    return "Caller needs: " + c["old_path"][-1]


# ---------- signature visual: the old phone tree, with where silent callers went ----------
def tree_svg(f, final):
    c = f["contract"]
    names = {d["id"]: d["label"] for d in f["destinations"]}
    res = final.get(f["id"], {})
    rows = []  # (depth, key, label, kind, test_status, dest)
    if c["menus"]:
        root = next(m for m in c["menus"] if not m["path"])

        def walk(menu, depth):
            for k, label in menu["options"].items():
                if k == "*":
                    continue
                sub = next((m for m in c["menus"] if m["path"] == menu["path"] + [label]), None)
                if sub:
                    rows.append((depth, k, label, "menu", None))
                    walk(sub, depth + 1)
                else:
                    e = next((x for x in c["endpoints"] if x["path"] == menu["path"] + [label]), None)
                    kind = ENDING.get(e["kind"], e["kind"]) if e else ""
                    case = next((v for v in res.values() if v["old_path"] == menu["path"] + [label]), None)
                    rows.append((depth, k, label, kind, case))
        walk(root, 0)
        off = res.get(f"{f['id']}.off_menu")
        fb = off["expect"].get("destination") if off else None
        rows.append((0, "", "no key or wrong key", "fallback:" + (names.get(fb, fb) if fb else "goodbye, no transfer"), off))
    else:
        for e in c["endpoints"]:
            if not e.get("dest"):
                continue
            case = next((v for v in res.values() if v["old_path"] == e["conditions"]), None)
            rows.append((1, "", f"check returns {e['conditions'][-1].split('=')[-1].strip()}",
                         ENDING.get(e["kind"], e["kind"]), case))
        rows.insert(0, (0, "", "personal number, then identity check", "menu", None))

    rh, w = 40, 740
    h = rh * len(rows) + 8
    out = [f'<svg class="tree" viewBox="0 0 {w} {h}" role="img" '
           f'aria-label="{E(NAMES[f["id"]])}: the old phone menu, one row per option">']
    stack = {}
    for i, (d, k, label, kind, case) in enumerate(rows):
        y = 8 + i * rh
        x = 4 + d * 150
        cy = y + 15
        fallback = kind.startswith("fallback:")
        if d > 0 and (d - 1) in stack:
            px, py = stack[d - 1]
            out.append(f'<path class="edge" d="M{px} {py} V{cy} H{x}"/>')
        if kind == "menu":
            stack[d] = (x + 14, y + 30)
            for dd in list(stack):
                if dd > d:
                    del stack[dd]
        label = label.replace("I D", "ID")
        lab = label if kind != "menu" or len(label) < 40 else label[:38].rstrip(" ,") + "..."
        cls = "node fb" if fallback else ("node menu" if kind == "menu" else "node")
        tw = min(len(lab) * 7.2 + (34 if k else 16), 330)
        out.append(f'<g class="{cls}"><title>{E(label)}</title>'
                   f'<rect x="{x}" y="{y}" width="{tw:.0f}" height="30" rx="8"/>')
        if k:
            out.append(f'<text class="key" x="{x + 11}" y="{cy + 4.5}">{E(k)}</text>')
        out.append(f'<text x="{x + (26 if k else 10)}" y="{cy + 4.5}">{E(lab)}</text></g>')
        if fallback:
            dest = kind.split(":", 1)[1]
            ax = x + tw + 10
            out.append(f'<path class="edge dash" d="M{ax} {cy} H{ax + 40}"/>'
                       f'<text class="dest" x="{ax + 48}" y="{cy + 4.5}">{E(dest)}</text>')
        elif kind != "menu":
            out.append(f'<text class="end" x="{w - 32}" y="{cy + 4.5}" text-anchor="end">{E(kind)}</text>')
        if case is not None:
            ok = case["passed"]
            out.append(f'<rect class="sq {"pass" if ok else "fail"}" x="{w - 22}" y="{y + 7}" width="16" height="16" rx="4">'
                       f'<title>{"Agent kept this branch in every run" if ok else "Agent missed this branch in at least one run"}</title></rect>')
    out.append("</svg>")
    return "".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--final", default="v3")
    ap.add_argument("--first", default="v1")
    ap.add_argument("--fix", default="v2")
    a = ap.parse_args()
    flows = load_all()
    final_run, first_run, fix_run = load_run(a.final), load_run(a.first), load_run(a.fix)
    final, first, fix = cases_by_flow(final_run), cases_by_flow(first_run), cases_by_flow(fix_run)
    repeat = final_run["repeat"]

    total = sum(len(f["tests"]) for f in flows)
    passed = sum(c["passed"] for fl in final.values() for c in fl.values())
    runs_all = [r for fl in final.values() for c in fl.values() for r in c["runs"]]
    runs_ok = sum(r["routing_ok"] for r in runs_all)
    agree = sum((r["elevenlabs_eval"] == "success") == r["routing_ok"] for r in runs_all)
    credits = sum(int(r.get("credits") or 0) for r in runs_all)
    silent = [f for f in flows if any(c["kind"] == "off_menu" and not c["expect"].get("no_route") for c in f["tests"])]

    # verdict rows
    vrows = []
    for f in flows:
        res = final.get(f["id"], {})
        cells = []
        for t in f["tests"]:
            c = res.get(t["id"])
            st = "pass" if c and c["passed"] else "fail"
            cells.append(f'<a class="cell {st}" href="#case-{E(t["id"])}" data-case="{E(t["id"])}" '
                         f'aria-label="{E(NAMES[f["id"]])}: {E(human_case(t))}, {"passed" if st == "pass" else "failed"}"></a>')
        n = sum(1 for t in f["tests"] if res.get(t["id"], {}).get("passed"))
        go = n == len(f["tests"])
        vrows.append(f'''<div class="vrow"><div class="vwho"><b>{E(NAMES[f["id"]])}</b><span>{E(f["business"])}</span></div>
<div class="strip" role="group" aria-label="{E(NAMES[f["id"]])}: every case">{"".join(cells)}</div>
<div class="vscore"><b>{n}</b><span>of {len(f["tests"])} cases<br>kept in all {repeat} runs</span></div>
<span class="gate {"go" if go else "nogo"}">{"GO" if go else "NO-GO"}</span></div>''')

    # case table
    trs = []
    for f in flows:
        names = {d["id"]: d["label"] for d in f["destinations"]}
        for t in f["tests"]:
            c = final.get(f["id"], {}).get(t["id"])
            runs = c["runs"] if c else []
            ok = sum(r["routing_ok"] for r in runs)
            v1 = first.get(f["id"], {}).get(t["id"])
            hist = ("not run (credits ran out)" if not v1 else ("passed" if v1["passed"] else "failed: " + v1["runs"][0]["reason"]))
            tx = next((r for r in runs if not r["routing_ok"]), runs[0] if runs else None)
            convo = ""
            if tx:
                lines = []
                for m in tx["transcript"]:
                    who = {"agent": "Agent", "user": "Caller", "tool": "Tool call"}[m["role"]]
                    lines.append(f'<p class="{m["role"]}"><b>{who}</b> {E(m["text"])}</p>')
                convo = f'<details><summary>Read a call</summary><div class="convo">{"".join(lines)}</div></details>'
            old = " > ".join(t["old_path"]) if t["kind"] != "system_outcome" else "Lambda: " + t["old_path"][-1]
            res_cls = "v ok" if c and c["passed"] else "v bad"
            res_txt = f"{ok} of {len(runs)}" if runs else "not run"
            trs.append(f'''<tr id="case-{E(t["id"])}" data-tier="{f["id"]}"><td class="tx"><b>{E(human_case(t))}</b><div class="ch">Old menu: {E(old)}</div>{convo}</td>
<td>{E(expect_text(t["expect"], names))}{f'<div class="ch">{E(t["old_behavior"])}</div>' if t.get("old_behavior") else ""}</td>
<td class="{res_cls}">{res_txt}<div class="why">First run: {E(hist)}</div></td></tr>''')

    seg = ['<button type="button" role="radio" aria-checked="true" data-t="all">All&nbsp; <span>%d</span></button>' % total]
    seg += [f'<button type="button" role="radio" aria-checked="false" data-t="{f["id"]}">{E(NAMES[f["id"]])}&nbsp; <span>{len(f["tests"])}</span></button>' for f in flows]

    tseg = [f'<button type="button" role="radio" aria-checked="{"true" if i == 0 else "false"}" data-f="{f["id"]}">{E(NAMES[f["id"]])}</button>'
            for i, f in enumerate(flows)]
    trees = "".join(f'<div class="treebox" data-f="{f["id"]}"{"" if i == 0 else " hidden"}>{tree_svg(f, final)}</div>'
                    for i, f in enumerate(flows))

    notes = []
    for f in flows:
        a_ = json.loads((ROOT / "out" / f["id"] / "agent.json").read_text())
        items = "".join(f"<li>{E(n)}</li>" for n in a_["migration_notes"])
        notes.append(f'<details><summary><b>{E(NAMES[f["id"]])}</b> <span class="n">{len(a_["migration_notes"])} to confirm</span></summary>'
                     f'<p class="first">Agent opens with: <q>{E(a_["first_message"])}</q></p><ul>{items}</ul></details>')

    demo = json.loads((ROOT / "out" / "demo_agent.json").read_text()) if (ROOT / "out" / "demo_agent.json").exists() else None
    TRY = ""
    WIDGET = ""
    if demo:
        TRY = f'''<section class="try" aria-labelledby="try-h">
 <div><h2 id="try-h">Call the migrated medical line</h2>
 <p>This is the medical group's agent from the final pass, live on ElevenLabs. Open the call button at the bottom right, allow the microphone, and say what you need, the way a caller would. When the agent transfers you, the transfer shows up here.</p>
 <p class="small">Calls are capped at three minutes. Try "I need to check on a referral" or "is this procedure covered under my plan".</p></div>
 <div class="xfer" aria-live="polite"><h3>Transfer</h3><p id="xfer-out">No call yet.</p></div>
</section>'''
        WIDGET = (f'<elevenlabs-convai agent-id="{demo["agent_id"]}"></elevenlabs-convai>'
                  '<script src="https://unpkg.com/@elevenlabs/convai-widget-embed" async type="text/javascript"></script>'
                  '<script>const NAMES=' + json.dumps(demo["destinations"]) + ';'
                  'const w=document.querySelector("elevenlabs-convai");'
                  'w&&w.addEventListener("elevenlabs-convai:call",e=>{e.detail.config.clientTools={route_call:({destination,caller_summary})=>{'
                  'const o=document.getElementById("xfer-out");o.innerHTML="";const b=document.createElement("b");b.textContent=NAMES[destination]||destination;'
                  'const s=document.createElement("span");s.textContent=caller_summary||"";o.append(b,s);return "transferred";}}});</script>')

    # history
    v1_total = sum(len(x) for x in first.values())
    v1_pass = sum(c["passed"] for x in first.values() for c in x.values())

    page = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>IVR to voice agent migration kit</title>
<meta name="description" content="Five Amazon Connect sample phone menus converted to ElevenLabs voice agents; {passed} of {total} test cases kept in all {repeat} simulated runs.">
<style>
{STYLE}
</style></head><body><main>
<div class="head">
<h1>IVR to voice agent migration kit</h1>
<p class="lead">It reads an Amazon Connect contact flow, the export behind a press-1-for phone menu, and turns it into an ElevenLabs voice agent. Every place the old menu could send a caller becomes a simulated call on ElevenLabs, checked in code against where the old menu sent that caller.</p>
</div>

<section class="verdict" aria-labelledby="verdict-h">
 <div class="vhead"><h2 id="verdict-h">{passed} of {total} cases kept in all {repeat} runs</h2><p>Gate: <b>the agent sends each caller where the old menu did, once, then ends its part of the call</b></p></div>
 {"".join(vrows)}
 <div class="legend"><span><i class="pass"></i>Kept in every run</span><span><i class="fail"></i>Missed in at least one run</span><span>Each square is one case. Select one to read its call.</span></div>
</section>

{TRY}
<div class="layout">
<div class="content">
 <h2 id="why">Why start from the old flow</h2>
 <p class="point">Most voice agent deployments replace a phone menu someone built years ago, and that menu is the only written record of where each caller should go. The kit treats it as the answer key: <b>the routing contract is pulled out in code, and no model touches it.</b> Claude writes only the agent's prompt. ElevenLabs' own simulation tests then play a caller for each old outcome, and a test passes only if the agent's transfer lands where the old menu sent that caller.</p>

 <h2 id="tree">What the old menus did</h2>
 <p class="note">Each row is a key a caller could press. The last row is the part nobody writes down: where callers who press nothing or the wrong key end up. In {len(silent)} of the 4 menus those callers went to a default line the menu never mentions. The agent tests play that as a caller whose need fits no option.</p>
 <div class="seg" role="radiogroup" aria-label="Pick a phone menu" id="treeseg">{"".join(tseg)}</div>
 <div class="treewrap">{trees}</div>
 <div class="legend tl"><span><i class="pass"></i>Agent kept this branch in every run</span><span><i class="fail"></i>Missed at least once</span><span><i class="dash"></i>Unwritten default route</span></div>

 <h2 id="detail">Every case</h2>
 <div class="seg" role="radiogroup" aria-label="Filter by phone menu" id="caseseg">{"".join(seg)}</div>
 <div class="scroll"><table class="t" id="cases"><thead><tr><th>Simulated caller</th><th>Must be sent to</th><th>Runs kept</th></tr></thead><tbody>
 {"".join(trs)}
 </tbody></table></div>

 <h2 id="found">What the runs found</h2>
 <p class="note">The first pass kept {v1_pass} of {v1_total} cases on four menus before the account ran out of test credits. Four more rounds, each a full pass of three runs, got to {passed} of {total}. The misses were the useful part:</p>
 <ul class="found">
  <li><b>The medical menu files coverage questions under providers.</b> A patient asking whether a procedure is covered was sent to scheduling, because the old menu only offers eligibility on the provider branch. The agent now routes by topic for any caller, and that change is on the list for the business to confirm.</li>
  <li><b>Overlapping options need a business rule, and the agent should not invent one.</b> On the lender line, "my auto loan payment" fits both Auto and Payments. The first fix told the agent the auto loan always wins, and the next full pass sent a payment caller to Auto. The airline line had the same gap between reservations and "something else" for flight status. Agents now route by what the caller needs done, and each overlap goes on the confirm list.</li>
  <li><b>A transfer has to end the agent's part of the call.</b> One agent transferred a caller twice when they kept talking after the handoff, and a read through the transcripts found others chatting on after "transferring", which the first scorer counted as passes. The gate now fails any call where the caller speaks again before the agent hangs up after the transfer. Rescored that way, the earlier pass fell to 15 of 22.</li>
 </ul>

 <h2 id="notes">What a deployment owner should confirm</h2>
 <p class="note">Claude writes these alongside each agent: behaviors in the old flow that a voice agent changes, for the business to sign off before go-live.</p>
 <div class="notes">{"".join(notes)}</div>
</div>

<aside class="side" aria-label="About this build">
 <nav aria-label="On this page"><a href="#why">Why start from the old flow</a><a href="#tree">What the old menus did</a><a href="#detail">Every case</a><a href="#found">What the runs found</a><a href="#notes">What to confirm</a></nav>
 <div><h3>Data</h3><p>The five contact flows are Amazon Connect exports from public AWS sample repos (aws-samples and aws-solutions-library-samples; links in flows.yml). They are sample flows, and some end in placeholder closing messages. Callers are simulated by ElevenLabs agent testing, and route_call is a mocked webhook standing in for the contact center transfer, as is the identity tool, so no real call or system is touched. Simulated calls are text, so speech recognition is not tested here. The call card at the top runs a live copy of the medical agent whose transfer is shown on this page, so no call is routed anywhere. The agents run on {E(final_run["agent_llm"])}. ElevenLabs' own judge agreed with the code check on {agree} of {len(runs_all)} calls; the page uses the code check. The final pass used {credits:,} ElevenLabs credits.</p></div>
 <div><h3>Run it yourself</h3><p>Python 3.12 with an ElevenLabs and an Anthropic key.</p><pre>pip install -r requirements.txt
rm out/state.json   # it holds this account&#x27;s agent ids
python scripts/run.py --label mine --repeat 3</pre></div>
 <div><a class="pill" href="https://github.com/pg2342-hub/{REPO}">Code on GitHub</a></div>
</aside>
</div>
</main>
<script>
function segs(id,fn){{const bs=[...document.querySelectorAll('#'+id+' button')];bs.forEach(b=>b.addEventListener('click',()=>{{bs.forEach(x=>x.setAttribute('aria-checked',String(x===b)));fn(b)}}))}}
segs('caseseg',b=>{{const t=b.dataset.t;document.querySelectorAll('#cases tbody tr').forEach(r=>r.hidden=!(t==='all'||r.dataset.tier===t))}});
segs('treeseg',b=>{{document.querySelectorAll('.treebox').forEach(x=>x.hidden=x.dataset.f!==b.dataset.f)}});
document.querySelectorAll('.cell').forEach(c=>c.addEventListener('click',()=>{{
 document.querySelectorAll('#caseseg button')[0].click();
 document.querySelectorAll('#cases tr.lit').forEach(r=>r.classList.remove('lit'));
 const row=document.getElementById('case-'+c.dataset.case);row&&row.classList.add('lit');
}}));
</script>{WIDGET}</body></html>'''
    (ROOT / "docs").mkdir(exist_ok=True)
    # house rule: no em or en dashes in visible text, including quoted transcripts
    page = page.replace(" I D", " ID").replace(" \u2014 ", ", ").replace("\u2014", ", ").replace("\u2013", " to ")
    (ROOT / "docs" / "index.html").write_text(page)
    print("wrote docs/index.html", passed, "/", total, "agree", agree, "/", len(runs_all), "credits", credits)


STARTER = (Path(__file__).resolve().parents[2] / "build-standards" / "templates" / "starter.html")
base = STARTER.read_text().split("<style>")[1].split("/* ---- page-specific rules go here ---- */")[0] if STARTER.exists() else ""
STYLE = base + """
.strip{grid-template-columns:repeat(8,minmax(0,1fr));max-width:300px}
.content h2{margin-top:56px}
.treewrap{overflow-x:auto;border:1px solid var(--rule);border-radius:16px;background:#f7f7f5;padding:18px}
.tree{display:block;min-width:680px;width:100%;height:auto}
.tree .node rect{fill:var(--paper);stroke:var(--rule)}
.tree .node.menu rect{fill:var(--ink)}.tree .node.menu text{fill:var(--paper)}
.tree .node.fb rect{stroke:var(--ink);stroke-dasharray:4 3}
.tree text{font:400 13px var(--sans);fill:var(--ink)}
.tree .key{font:500 12px var(--mono);fill:var(--green)}
.tree .node.menu .key{fill:var(--green-wash)}
.tree .end,.tree .dest{font:400 12px var(--mono);fill:var(--ink-2)}
.tree .dest{fill:var(--ink)}
.tree .edge{fill:none;stroke:var(--ink-2);stroke-width:1.2}
.tree .edge.dash{stroke:var(--ink);stroke-dasharray:4 3}
.tree .sq.pass{fill:var(--green)}.tree .sq.fail{fill:var(--paper);stroke:var(--ink);stroke-width:1.5}
.legend.tl{border:0;padding:12px 2px}
.legend .dash{width:22px;height:0;border:0;border-top:1.5px dashed var(--ink);border-radius:0}
.t{width:100%}.t td{vertical-align:top}
details summary{cursor:pointer;color:var(--ink-2);font-size:14px;margin-top:8px}
.convo{margin-top:8px;border-left:1px solid var(--rule);padding-left:12px;font-size:14px}
.convo p{margin:0 0 6px}.convo .tool{font-family:var(--mono);font-size:12px;color:var(--green-deep)}
.found li{margin-bottom:10px;max-width:44em}
.try{margin:24px 0 0;display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:24px;border:1px solid var(--rule);border-radius:16px;padding:22px 24px;background:var(--paper)}
.try h2{all:unset;display:block;font:300 22px/1.2 var(--serif);margin-bottom:8px}
.try p{margin:0 0 8px;max-width:40em}.try .small{color:var(--ink-2);font-size:14px}
.xfer{align-self:start;border:1px solid var(--rule);border-radius:12px;background:#f7f7f5;padding:14px 16px}
.xfer h3{margin:0 0 6px;font:500 13px/1.3 var(--mono);color:var(--ink-2)}
.xfer p{margin:0;color:var(--ink-2)}.xfer b{display:block;font:300 22px/1.2 var(--serif);color:var(--green-deep)}.xfer span{display:block;font-size:14px;margin-top:4px}
@media (max-width:800px){.try{grid-template-columns:minmax(0,1fr)}}
.notes details{border-top:1px solid var(--rule-soft);padding:12px 0}
.notes summary{font-size:16px;color:var(--ink)}
.notes summary .n{color:var(--ink-2);margin-left:8px}
.notes ul{font-size:15px;max-width:44em}.notes .first{font-size:15px;color:var(--ink-2)}
@media (max-width:640px){.strip{max-width:none}}
"""

if __name__ == "__main__":
    main()
