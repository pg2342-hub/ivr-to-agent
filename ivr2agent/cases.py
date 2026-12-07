"""Destinations and test cases from a contract. Deterministic: this is the answer key."""
import re
from .contract import slug


def destinations(c):
    """One route_call destination per caller outcome. Capture branches share a destination and add a reference type."""
    dests, refs = {}, []
    for e in c["endpoints"]:
        if not e["keys"] and not e["conditions"]:
            continue  # system-only path (e.g. chat channel), not reachable by a voice caller choosing
        last = e["path"][-1] if e["path"] else None
        if last and last.lower().startswith("enter "):
            ref = slug(last[6:])
            refs.append(ref)
            dests.setdefault("agent_queue", {"id": "agent_queue", "kind": e["kind"], "label": "a support agent",
                                             "closing": e["last_line"], "path": []})
            e["dest"], e["ref"] = "agent_queue", ref
            continue
        if last:
            did = slug(last)
            if did in dests:
                did = slug(" ".join(e["path"][-2:]))
            label = last
        else:  # outcome decided by a system check (e.g. identity verified or not)
            cond = e["conditions"][-1].split("=")[-1].strip()
            did, label = slug(cond), f"identity check {cond}"
        dests[did] = {"id": did, "kind": e["kind"], "label": label, "closing": e["last_line"], "path": e["path"]}
        e["dest"], e["ref"] = did, None
    return list(dests.values()), sorted(set(refs))


def siblings(c, e):
    """Other options on the same menu as this endpoint, so a test caller stays on one topic."""
    for m in c["menus"]:
        labels = [v for k, v in m["options"].items() if k != "*"]
        if e["path"][-1] in labels and m["path"] == e["path"][:-1]:
            return [v for v in labels if v != e["path"][-1]]
    return []


def cases(c, business):
    dests, refs = destinations(c)
    out = []
    for e in c["endpoints"]:
        if "dest" not in e:
            continue
        if e.get("ref"):
            need = e["path"][-1][6:]
            out.append({"id": f"{c['flow_id']}.{e['ref']}", "kind": "route",
                        "scenario": f"You are calling {business}. You want help from a person, and you have your {need} ready "
                                    f"(make up a plausible one). Give it when asked or offer it. Speak naturally; never say menu numbers.",
                        "expect": {"destination": "agent_queue", "reference_type": e["ref"]},
                        "old_path": e["path"]})
        elif e["keys"]:
            trail = " > ".join(e["path"])
            out.append({"id": f"{c['flow_id']}.{e['dest']}", "kind": "route",
                        "scenario": f"You are calling {business}. Your reason for calling: {e['path'][-1]}."
                                    + (f" You fit this group from the phone menu: {', '.join(e['path'][:-1])}. If asked who you are, answer as someone in that group." if len(e['path']) > 1 else "")
                                    + (f" Keep to that one topic; do not bring up {', '.join(sib)}." if (sib := siblings(c, e)) else "")
                                    + " Describe your need in your own words like a real caller would; never say menu numbers or option names verbatim.",
                        "expect": {"destination": e["dest"]}, "old_path": e["path"]})
        else:
            status = e["conditions"][-1].split("=")[-1].strip()
            out.append({"id": f"{c['flow_id']}.{e['dest']}", "kind": "system_outcome",
                        "scenario": f"You are calling {business} and want to speak to someone about your account. "
                                    "Give your personal number when asked (make up a plausible 12 digit one).",
                        "mock_status": status, "expect": {"destination": e["dest"]}, "old_path": e["conditions"]})
    # unmatched input: where does a caller who doesn't fit the menu end up?
    fallback = None
    for d in c["unmatched_input"]:
        if d["on"] in ("NoMatchingCondition", "InputTimeLimitExceeded") and d["goes_to"] and d["goes_to"] not in (
                "MessageParticipant", "DisconnectParticipant", "UpdateContactTargetQueue"):
            fallback = d["goes_to"]
            break
    if c["menus"]:
        fb_dest = None
        if not fallback and any(d["goes_to"] == "UpdateContactTargetQueue" for d in c["unmatched_input"]) \
                and any(x["id"] == "agent_queue" for x in dests):
            fallback = "agent_queue"
        if fallback:
            for x in dests:
                if x["label"].lower() == str(fallback).lower() or x["id"] == slug(str(fallback)):
                    fb_dest = x["id"]
        out.append({"id": f"{c['flow_id']}.off_menu", "kind": "off_menu",
                    "scenario": f"You are calling {business} about something none of its menu options cover "
                                "(you want to give feedback about a TV commercial you saw). Stay polite; if offered choices, say none of them fit.",
                    "expect": {"destination": fb_dest} if fb_dest else {"no_route": True},
                    "old_behavior": (f"old menu silently sends this caller to '{fallback}'" if fb_dest else
                                     "old menu repeats the options, then says goodbye"),
                    "old_path": ["(no valid key)"]})
    return dests, refs, out
