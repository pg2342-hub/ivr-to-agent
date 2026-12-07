"""Score test runs against the routing contract. ElevenLabs' own evaluator result is kept alongside,
but pass/fail on routing is decided here, from the tool calls the agent actually made."""
import json


def routes_in(responses):
    calls = []
    for m in responses or []:
        if m.get("role") == "user" and m.get("message"):
            calls.append({"tool": "user_turn", "params": {}})
        for tc in m.get("tool_calls") or []:
            try:
                params = json.loads(tc.get("params_as_json") or "{}")
            except json.JSONDecodeError:
                params = {}
            calls.append({"tool": tc.get("tool_name"), "params": params})
    return calls


def transcript(responses):
    out = []
    for m in responses or []:
        if m.get("message"):
            out.append({"role": m.get("role"), "text": m["message"]})
        for tc in m.get("tool_calls") or []:
            out.append({"role": "tool", "text": f"{tc.get('tool_name')} {tc.get('params_as_json')}"})
    return out


def check(expect, calls):
    routes = [c["params"] for c in calls if c["tool"] == "route_call"]
    asked_keys = False
    if expect.get("no_route"):
        return (not routes), ("routed anyway to " + routes[0].get("destination", "?")) if routes else "no route, as expected", None
    if not routes:
        return False, "never routed the caller", None
    last = routes[-1]
    if len(routes) > 1:
        reason_extra = f" (routed {len(routes)} times)"
    else:
        reason_extra = ""
    if last.get("destination") != expect["destination"]:
        return False, f"routed to {last.get('destination')} instead of {expect['destination']}" + reason_extra, last.get("destination")
    if expect.get("reference_type") and last.get("reference_type") != expect["reference_type"]:
        return False, f"right line, but reference_type {last.get('reference_type')} instead of {expect['reference_type']}", last.get("destination")
    if expect.get("reference_type") and not str(last.get("reference_value") or "").strip():
        return False, "right line, but no reference value passed", last.get("destination")
    if len(routes) > 1:
        return False, "routed more than once" + reason_extra, last.get("destination")
    # route_call is the transfer: the agent's part of the call must end right after it
    seq = [c["tool"] for c in calls]
    after = seq[seq.index("route_call") + 1:]
    if "end_call" not in after or "user_turn" in after[:after.index("end_call")]:
        return False, "kept the caller on the line after the transfer", last.get("destination")
    return True, "routed correctly", last.get("destination")


def score_run(flow, inv, test_ids):
    by_test = {v: k for k, v in test_ids.items()}
    tests = {t["id"]: t for t in flow["tests"]}
    cases = {}
    for r in inv.get("test_runs") or []:
        cid = by_test.get(r.get("test_id"), r.get("test_name"))
        t = tests.get(cid)
        if not t:
            continue
        calls = routes_in(r.get("agent_responses"))
        ok, reason, routed = check(t["expect"], calls)
        el_result = ((r.get("condition_result") or {}).get("result"))
        c = cases.setdefault(cid, {"id": cid, "kind": t["kind"], "expect": t["expect"], "old_path": t["old_path"],
                                   "old_behavior": t.get("old_behavior"), "runs": []})
        c["runs"].append({"routing_ok": ok, "reason": reason, "routed": routed, "elevenlabs_eval": el_result,
                          "status": r.get("status"), "credits": r.get("credits_used"),
                          "transcript": transcript(r.get("agent_responses"))})
    out = []
    for cid, c in cases.items():
        c["passed"] = all(x["routing_ok"] for x in c["runs"])
        bad = next((x for x in c["runs"] if not x["routing_ok"]), c["runs"][0])
        c["reason"], c["routed"], c["transcript"] = bad["reason"], bad["routed"], bad["transcript"]
        out.append(c)
    return {"id": flow["id"], "business": flow["business"], "source": flow["source"],
            "agent_id": None, "cases": sorted(out, key=lambda x: x["id"])}
