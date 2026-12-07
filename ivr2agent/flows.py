"""Load flows.yml and build contract, destinations, tests for each flow."""
import yaml
from .contract import build
from .cases import cases


def load_all(path="flows.yml"):
    cfg = yaml.safe_load(open(path))["flows"]
    out = []
    for f in cfg:
        c = build(f["file"], f["id"], f["business"])
        dests, refs, tests = cases(c, f["business"])
        ren = f.get("rename_destinations") or {}
        for d in dests:
            d["id"] = ren.get(d["id"], d["id"])
        for t in tests:
            for k in ("destination",):
                if t["expect"].get(k) in ren:
                    t["expect"][k] = ren[t["expect"][k]]
            t["id"] = f"{f['id']}.{t['id'].split('.', 1)[1]}"
            t["id"] = t["id"].replace(".complete", ".identity_verified").replace(".pending", ".identity_not_verified")
        out.append({**f, "contract": c, "destinations": dests, "refs": refs, "tests": tests})
    return out
