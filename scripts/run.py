"""Convert every flow to an ElevenLabs agent, create one simulation test per old-flow outcome, run them, score them.

Usage (in GitHub Actions, where ELEVENLABS_API_KEY and ANTHROPIC_API_KEY are set):
  python scripts/run.py --label v1 [--repeat 1] [--only medical,airline] [--rewrite] [--fix-from v1]
"""
import argparse, json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ivr2agent.flows import load_all
from ivr2agent.convert import write_agent
from ivr2agent.eleven import Eleven
from ivr2agent.score import score_run

OUT = Path("out")
STATE = OUT / "state.json"
AGENT_LLM = "claude-haiku-5-5"   # the voice agent's own model: fast enough for live calls
# Added to every agent's prompt in code, not by the model: route_call is a transfer, so the agent's part of the call ends there.
HANDOFF_RULE = ("Calling route_call transfers the caller, and the transfer is final. Call route_call exactly once per call. This rule overrides anything above. "
                "Right after it returns, say one short goodbye line, then call end_call. Never call route_call a second time, "
                "even if the caller keeps talking.")
ROUTE_URL = "https://pranavgudise.dev/ivr-to-agent/api/route"  # stands in for the contact-center routing endpoint; mocked in every test


def route_tool(flow):
    dest_ids = [d["id"] for d in flow["destinations"]]
    props = {
        "destination": {"type": "string", "enum": dest_ids,
                        "description": "Where the caller should go. One of: " +
                                       "; ".join(f"{d['id']} = {d['label']}" for d in flow["destinations"])},
        "caller_summary": {"type": "string", "description": "One sentence on what the caller needs, for the person who picks up"},
    }
    req = ["destination", "caller_summary"]
    if flow["refs"]:
        props["reference_type"] = {"type": "string", "enum": flow["refs"], "description": "Which reference the caller gave"}
        props["reference_value"] = {"type": "string", "description": "The reference value exactly as confirmed with the caller"}
        req += ["reference_type", "reference_value"]
    return {"type": "webhook", "name": "route_call",
            "description": "Send the caller to a destination in the contact center. Call once, after you know where they belong.",
            "api_schema": {"url": ROUTE_URL, "method": "POST",
                           "request_body_schema": {"type": "object", "properties": props, "required": req}}}


def extra_tools(flow):
    out = []
    for t in flow.get("tools") or []:
        out.append({"type": "webhook", "name": t["name"],
                    "description": f"{t['replaces']}. Returns {t['returns']}.",
                    "api_schema": {"url": ROUTE_URL.replace("route", t["name"]), "method": "POST",
                                   "request_body_schema": {"type": "object",
                                                           "properties": {k: {"type": "string", "description": v} for k, v in t["params"].items()},
                                                           "required": list(t["params"])}}})
    return out


def success_condition(flow, t):
    e = t["expect"]
    names = {d["id"]: d["label"] for d in flow["destinations"]}
    if e.get("no_route"):
        return ["The agent does not send the caller to any destination (route_call is never called), tells the caller what this line can help with, and ends the call politely."]
    s = f"The agent calls route_call with destination {e['destination']} ({names.get(e['destination'], '')})."
    if e.get("reference_type"):
        s += f" It passes reference_type {e['reference_type']} and the reference value the caller gave."
    return [s, "The agent never asks the caller to press keys or reads out a numbered menu."]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--only", default="")
    ap.add_argument("--tests", default="", help="comma list of test ids to run (default all)")
    ap.add_argument("--rewrite", action="store_true", help="ask Claude to write the agent again")
    ap.add_argument("--fix-from", default="", help="label of a run whose failures Claude should fix")
    args = ap.parse_args()

    OUT.mkdir(exist_ok=True)
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    el = Eleven()
    flows = [f for f in load_all() if not args.only or f["id"] in args.only.split(",")]
    results = {"label": args.label, "repeat": args.repeat, "agent_llm": AGENT_LLM, "started": time.time(), "flows": []}

    for f in flows:
        fs = state.setdefault(f["id"], {"tests": {}})
        agent_file = OUT / f["id"] / "agent.json"
        agent_file.parent.mkdir(parents=True, exist_ok=True)
        if args.rewrite or not agent_file.exists():
            fix = None
            if args.fix_from:
                prev = json.loads((OUT / "runs" / f"{args.fix_from}.json").read_text())
                pf = next((x for x in prev["flows"] if x["id"] == f["id"]), None)
                fix = []
                for c in (pf or {}).get("cases", []):
                    bad = [r for r in c.get("runs", []) if not r["routing_ok"]]
                    if bad:
                        fix.append({"test": c["id"], "expected": c["expect"], "agent_routed_to": bad[0].get("routed"),
                                    "why": bad[0].get("reason"), "transcript": bad[0].get("transcript", [])})
                if not fix:
                    print(f["id"], "no failures to fix; keeping agent")
            if fix is not None and not fix and agent_file.exists():
                agent = json.loads(agent_file.read_text())
            else:
                tools_desc = [{"name": t["name"], "replaces": t["replaces"], "returns": t["returns"]} for t in f.get("tools") or []]
                agent = write_agent(f["contract"], f["destinations"], f["refs"], tools_desc, f["business"], fix_notes=fix)
                if agent_file.exists():
                    hist = OUT / f["id"] / "history"
                    hist.mkdir(exist_ok=True)
                    (hist / f"agent_before_{args.label}.json").write_text(agent_file.read_text())
                agent_file.write_text(json.dumps(agent, indent=1))
        agent = json.loads(agent_file.read_text())

        # tools
        fs["route_tool"] = el.upsert_tool(fs.get("route_tool"), route_tool(f), mocks=[{"mock_result": '{"status": "transferred"}'}])
        extra = {}
        for cfg in extra_tools(f):
            extra[cfg["name"]] = el.upsert_tool(fs.get("tools", {}).get(cfg["name"]), cfg)
        fs["tools"] = extra
        conv = {"agent": {"first_message": agent["first_message"], "language": "en",
                          "prompt": {"prompt": agent["system_prompt"] + "\n\n" + HANDOFF_RULE, "llm": AGENT_LLM, "temperature": 0,
                                     "tool_ids": [fs["route_tool"], *extra.values()],
                                     "built_in_tools": {"end_call": {"type": "system", "name": "end_call", "description": "",
                                                                     "params": {"system_tool_type": "end_call"}}}}}}
        fs["agent_id"] = el.upsert_agent(fs.get("agent_id"), f"ivr-to-agent: {f['id']}", conv)

        # tests
        ids = []
        for t in f["tests"]:
            if args.tests and t["id"] not in args.tests.split(","):
                continue
            overrides = {}
            if t["kind"] == "system_outcome":
                tid = extra["verify_identity"]
                overrides[tid] = [{"mock_result": json.dumps({"status": "complete", "givenName": "Anna"} if t["mock_status"] == "complete" else {"status": "pending"})}]
            body = {"type": "simulation", "name": t["id"], "simulation_scenario": t["scenario"],
                    "success_conditions": success_condition(f, t), "simulation_max_turns": 16,
                    "tool_mock_config": {"mocking_strategy": "all", "fallback_strategy": "raise_error"}}
            if overrides:
                body["tool_mock_overrides"] = overrides
            fs["tests"][t["id"]] = el.upsert_test(fs["tests"].get(t["id"]), body)
            ids.append(fs["tests"][t["id"]])
        STATE.write_text(json.dumps(state, indent=1))
        if not ids:
            continue
        inv_id = el.run_tests(fs["agent_id"], ids, repeat=args.repeat, name=f"{f['id']} {args.label}")
        inv = el.wait_invocation(inv_id)
        (OUT / f["id"] / "invocations").mkdir(exist_ok=True)
        (OUT / f["id"] / "invocations" / f"{args.label}.json").write_text(json.dumps(inv, indent=1))
        results["flows"].append(score_run(f, inv, fs["tests"]))
        print(f["id"], "done", sum(c["passed"] for c in results["flows"][-1]["cases"]), "/", len(results["flows"][-1]["cases"]))

    (OUT / "runs").mkdir(exist_ok=True)
    (OUT / "runs" / f"{args.label}.json").write_text(json.dumps(results, indent=1))
    STATE.write_text(json.dumps(state, indent=1))


if __name__ == "__main__":
    main()
