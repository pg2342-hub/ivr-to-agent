"""Turn a parsed flow into a routing contract: menus, options, endpoints, captures, defaults.
Deterministic. The contract is the answer key for tests, so no model touches it."""
import re
from .parse import load, TERMINAL

OPT_PATTERNS = [
    r"^(?:for|if you(?:'re| are) calling about|if you need) (.+?),?\s*press (\d|star|\*)$",
    r"^press (\d|star|\*),? (?:for|if you are calling about|if you need help|if you need|to) (.+)$",
    r"^to (.+?),?\s*press (\d|star|\*)$",
]


def clean(t):
    t = re.sub(r"<[^>]+>", " ", t or "")
    return re.sub(r"\s+", " ", t).strip()


def options(menu_text):
    raw = re.sub(r"<[^>]+>", " ", menu_text or "")
    # split into clauses: sentences, lines, and "press N, for" chains
    parts = re.split(r"[.\n]|(?<=press \d),|(?<=Press \d),", raw)
    out = {}
    for part in parts:
        part = clean(part).strip(" ,")
        subs = re.split(r",\s*(?=press \d)", part, flags=re.I) if re.match(r"press", part, re.I) else [part]
        for sub in subs:
            sub = sub.strip(" ,")
            for i, pat in enumerate(OPT_PATTERNS):
                m = re.match(pat, sub, flags=re.I)
                if m:
                    label, key = (m.group(1), m.group(2)) if i != 1 else (m.group(2), m.group(1))
                    key = "*" if key.lower() == "star" else key
                    out.setdefault(key, label.strip())
                    break
    return out


def slug(s):
    s = re.sub(r"\bI D\b", "ID", s)
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:60]


def build(path, flow_id, title):
    f = load(path)
    acts = {a["Identifier"]: a for a in f["Actions"]}

    def P(a):
        return a.get("Parameters") or {}

    def T(a):
        return a.get("Transitions") or {}

    endpoints, defaults, captures, lambdas, notes = {}, [], [], [], []
    menus = {}

    def follow(aid, trail, seen, said, attrs, queue_set):
        """Walk non-menu steps until the next menu or a terminal; returns list of (kind, data)."""
        a = acts.get(aid)
        if a is None or aid in seen:
            return [("loop", {"trail": trail})]
        seen = seen | {aid}
        ty, p, t = a["Type"], P(a), T(a)
        txt = clean(p.get("Text") or p.get("SSML"))
        if ty == "GetParticipantInput" and p.get("StoreInput") != "True" and t.get("Conditions"):
            return [("menu", {"id": aid, "trail": trail, "said": said, "attrs": attrs})]
        if ty == "GetParticipantInput":
            captures.append({"prompt": txt, "after": [x["label"] for x in trail],
                             "max_len": ((p.get("InputValidation") or {}).get("CustomValidation") or {}).get("MaximumLength")})
        if ty == "InvokeLambdaFunction":
            lambdas.append({"name": (p.get("LambdaFunctionARN") or "lambda").split(":")[-1],
                            "inputs": sorted((p.get("LambdaInvocationAttributes") or {}).keys()),
                            "after": [x["label"] for x in trail]})
        if ty == "UpdateContactAttributes":
            attrs = {**attrs, **{k: v for k, v in (p.get("Attributes") or {}).items() if not str(v).startswith("$.")}}
        if ty == "UpdateContactTargetQueue":
            queue_set = True
        if txt and ty != "GetParticipantInput":
            said = said + [txt]
        if ty in TERMINAL or (not t.get("NextAction") and not t.get("Conditions")):
            return [("end", {"type": ty, "trail": trail, "said": said, "attrs": attrs, "queue": queue_set})]
        res = []
        if t.get("Conditions") and ty == "Compare":
            for c in t["Conditions"]:
                ops = c["Condition"].get("Operands") or ["?"]
                res += follow(c["NextAction"], trail, seen, said, attrs, queue_set) if False else \
                    [("cond", {"value": p.get("ComparisonValue"), "eq": ops[0], "next": c["NextAction"],
                               "trail": trail, "said": said, "attrs": attrs, "queue": queue_set, "seen": seen})]
            if t.get("NextAction"):
                res += follow(t["NextAction"], trail, seen, said, attrs, queue_set)
            return res
        if ty == "Loop":
            return follow(t["NextAction"], trail, seen, said, attrs, queue_set)
        return follow(t["NextAction"], trail, seen, said, attrs, queue_set)

    def expand(items):
        out = []
        for kind, d in items:
            if kind == "cond":
                sub = follow(d["next"], d["trail"] + [{"label": f"{d['value']} = {d['eq']}", "key": None, "system": True}],
                             d["seen"], d["said"], d["attrs"], d["queue"])
                out += expand(sub)
            else:
                out.append((kind, d))
        return out

    queue = [(f["StartAction"], [], {}, [])]
    visited_menus = set()
    while queue:
        start, trail, attrs, said = queue.pop(0)
        for kind, d in expand(follow(start, trail, frozenset(), said, attrs, False)):
            if kind == "menu":
                a = acts[d["id"]]
                raw = P(a).get("Text") or P(a).get("SSML")
                text = clean(raw)
                opts = options(raw)
                mkey = text
                if mkey not in menus:
                    menus[mkey] = {"text": text, "options": opts, "path": [x["label"] for x in d["trail"] if not x.get("system")]}
                sig = (mkey, tuple(x["label"] for x in d["trail"]))
                if sig in visited_menus:
                    continue
                visited_menus.add(sig)
                t = T(a)
                for c in t.get("Conditions") or []:
                    key = (c["Condition"].get("Operands") or ["?"])[0]
                    label = opts.get(key, f"option {key}")
                    if key == "*":
                        continue  # back navigation, handled by the agent conversationally
                    queue.append((c["NextAction"], d["trail"] + [{"label": label, "key": key}], d["attrs"], d["said"]))
                for e in t.get("Errors") or []:
                    nxt = acts.get(e["NextAction"])
                    # where does an unmatched or silent caller end up?
                    tgt = None
                    for c in t.get("Conditions") or []:
                        if c["NextAction"] == e["NextAction"]:
                            tgt = opts.get(c["Condition"]["Operands"][0], c["Condition"]["Operands"][0])
                    if tgt is None and nxt is not None:
                        nt = T(nxt).get("NextAction")
                        for c in t.get("Conditions") or []:
                            if c["NextAction"] == nt:
                                tgt = opts.get(c["Condition"]["Operands"][0])
                    defaults.append({"menu": text[:80], "on": e["ErrorType"], "goes_to": tgt or (nxt["Type"] if nxt else None),
                                     "says": clean((P(nxt) or {}).get("Text")) if nxt else None})
            elif kind == "end":
                labels = [x["label"] for x in d["trail"] if not x.get("system")]
                sys_conds = [x["label"] for x in d["trail"] if x.get("system")]
                kind_ = {"TransferContactToQueue": "transfer_to_queue", "DisconnectParticipant": "message_and_hang_up",
                         "EndFlowExecution": "end", "TransferToFlow": "transfer_to_flow"}.get(d["type"], d["type"])
                eid = slug(labels[-1]) if labels else slug(kind_)
                if eid in endpoints and endpoints[eid]["path"] != labels:
                    eid = slug(" ".join(labels[-2:]))
                if sys_conds and not labels:
                    eid = slug(sys_conds[-1].split("=")[-1] + " " + kind_)
                key = (eid, kind_)
                if eid in endpoints and endpoints[eid]["kind"] != kind_:
                    eid = f"{eid}_{slug(kind_)}"
                endpoints.setdefault(eid, {"id": eid, "path": labels, "conditions": sys_conds, "kind": kind_,
                                           "last_line": d["said"][-1] if d["said"] else None,
                                           "attrs": d["attrs"], "keys": [x["key"] for x in d["trail"] if x.get("key")]})
    # drop duplicate default notes
    seen, dd = set(), []
    for x in defaults:
        k = (x["menu"], x["on"], x["goes_to"])
        if k not in seen:
            seen.add(k)
            dd.append(x)
    return {"flow_id": flow_id, "title": title, "source": path.split("/")[-1], "menus": list(menus.values()),
            "endpoints": list(endpoints.values()), "unmatched_input": dd, "captures": captures,
            "lambdas": lambdas}
