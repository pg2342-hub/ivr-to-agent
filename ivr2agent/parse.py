"""Parse an Amazon Connect flow export into a branch inventory (no model calls)."""
import json, sys
from pathlib import Path

TERMINAL = {"DisconnectParticipant", "TransferContactToQueue", "TransferToFlow",
            "TransferParticipantToThirdParty", "EndFlowExecution", "ConnectParticipantWithLexBot",
            "TransferContactToAgent", "CreateCallbackContact"}
SYSTEM_ERRORS = {"NoMatchingError", "QueueAtCapacity", "NoMatchingCondition"}


def load(path):
    d = json.loads(Path(path).read_text())
    if "Content" in d and isinstance(d["Content"], str):
        d = json.loads(d["Content"])
    if "Actions" not in d:
        raise ValueError("not a flow export")
    return d


def edges(a):
    t = a.get("Transitions") or {}
    out = []
    for c in t.get("Conditions", []) or []:
        cond = c.get("Condition", {})
        out.append(("condition", f"{cond.get('Operator')} {cond.get('Operands')}", c["NextAction"]))
    if t.get("NextAction"):
        out.append(("next", None, t["NextAction"]))
    for e in t.get("Errors", []) or []:
        out.append(("error", e.get("ErrorType"), e["NextAction"]))
    return out


def step(a, kind, label):
    p = a.get("Parameters") or {}
    ty = a["Type"]
    s = {"type": ty}
    if p.get("Text") or p.get("SSML"):
        s["say"] = p.get("Text") or p.get("SSML")
    if ty == "GetParticipantInput":
        s["input"] = "stored" if p.get("StoreInput") == "True" else "menu"
    if ty == "InvokeLambdaFunction":
        s["lambda"] = (p.get("LambdaFunctionARN") or "").split(":")[-1] or "lambda"
    if ty == "UpdateContactTargetQueue":
        s["queue"] = p.get("QueueId")
    if ty == "Compare":
        s["compare"] = p.get("ComparisonValue")
    if ty == "ConnectParticipantWithLexBot":
        s["lex"] = (p.get("LexV2Bot") or {}).get("AliasArn") or p.get("LexBot", {}).get("Name") or "lexbot"
    if ty in ("TransferToFlow", "InvokeFlowModule"):
        s["flow"] = p.get("ContactFlowId") or p.get("FlowModuleId")
    if kind != "next":
        s["took"] = f"{kind}:{label}"
    return s


def branches(flow, max_paths=500):
    acts = {a["Identifier"]: a for a in flow["Actions"]}
    out = []

    def walk(aid, path, seen, via):
        if len(out) >= max_paths:
            return
        a = acts.get(aid)
        if a is None:
            out.append({"steps": path, "end": "missing-block"})
            return
        s = step(a, *via)
        path = path + [s]
        if aid in seen:
            out.append({"steps": path, "end": "loop"})
            return
        seen = seen | {aid}
        es = edges(a)
        if a["Type"] in TERMINAL or not es:
            out.append({"steps": path, "end": a["Type"]})
            return
        for kind, label, nxt in es:
            walk(nxt, path, seen, (kind, label))

    walk(flow["StartAction"], [], frozenset(), ("next", None))
    for b in out:
        b["system_error"] = any(s.get("took", "").startswith("error:") and
                                s["took"].split(":", 1)[1] in SYSTEM_ERRORS and
                                "menu" != s.get("input") for s in b["steps"])
        b["caller_choices"] = [s["took"] for s in b["steps"] if s.get("took", "").startswith("condition:")]
        q = [s["queue"] for s in b["steps"] if s.get("queue")]
        b["queue"] = q[-1] if q else None
    return out


def summarize(path):
    f = load(path)
    bs = branches(f)
    caller = [b for b in bs if not b["system_error"]]
    return {"file": Path(path).name, "blocks": len(f["Actions"]), "paths": len(bs),
            "caller_paths": len(caller),
            "menus": sum(1 for a in f["Actions"] if a["Type"] == "GetParticipantInput"),
            "lambdas": sum(1 for a in f["Actions"] if a["Type"] == "InvokeLambdaFunction")}


if __name__ == "__main__":
    for p in sys.argv[1:]:
        try:
            print(json.dumps(summarize(p)))
        except ValueError as e:
            print(p, e)


def intents(flow):
    """Caller-facing routes: one per distinct (menu choices -> endpoint), error edges dropped."""
    acts = {a["Identifier"]: a for a in flow["Actions"]}
    routes = {}

    def walk(aid, seen, choices, ctx, said, calls, queue, inputs):
        a = acts.get(aid)
        if a is None or aid in seen or len(routes) > 400:
            return
        seen = seen | {aid}
        p = a.get("Parameters") or {}
        ty = a["Type"]
        txt = p.get("Text") or p.get("SSML")
        if txt:
            said = said + [txt]
        if ty == "InvokeLambdaFunction":
            calls = calls + [(p.get("LambdaFunctionARN") or "lambda").split(":")[-1]]
        if ty == "UpdateContactTargetQueue":
            queue = p.get("QueueId")
        if ty == "GetParticipantInput" and p.get("StoreInput") == "True":
            inputs = inputs + [txt]
        t = a.get("Transitions") or {}
        conds = t.get("Conditions") or []
        if ty in TERMINAL or (not conds and not t.get("NextAction")):
            end = ty
            target = queue if ty == "TransferContactToQueue" else (p.get("ContactFlowId") or p.get("ThirdPartyPhoneNumber"))
            key = (json.dumps(choices), end, str(target))
            routes.setdefault(key, {"choices": choices, "context": ctx, "end": end, "target": target,
                                    "said": said, "lambdas": calls, "inputs": inputs})
            return
        if ty == "GetParticipantInput" and conds:
            for c in conds:
                ops = c["Condition"].get("Operands")
                walk(c["NextAction"], seen, choices + [{"menu": txt, "press": ops[0] if ops else None}],
                     ctx, said, calls, queue, inputs)
            return
        if conds:
            for c in conds:
                walk(c["NextAction"], seen, choices, ctx + [f"{p.get('ComparisonValue')} {c['Condition'].get('Operator')} {c['Condition'].get('Operands')}"],
                     said, calls, queue, inputs)
        if t.get("NextAction"):
            walk(t["NextAction"], seen, choices, ctx + ([f"{p.get('ComparisonValue')} no match"] if conds else []),
                 said, calls, queue, inputs)

    walk(flow["StartAction"], frozenset(), [], [], [], [], None, [])
    return list(routes.values())


def menu_edges(flow):
    return [(a["Identifier"], c["Condition"].get("Operands", [None])[0])
            for a in flow["Actions"] if a["Type"] == "GetParticipantInput"
            for c in (a.get("Transitions") or {}).get("Conditions") or []]
