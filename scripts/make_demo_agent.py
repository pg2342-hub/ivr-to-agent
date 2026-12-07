"""Create or update a public talk-to-it copy of one migrated agent, for the widget on the demo page.

The tested agent stays as it is. This copy swaps the route_call webhook for a client tool, so the page itself
shows where the caller was sent, and it is capped (call length, daily calls) because every call uses credits.
    python scripts/make_demo_agent.py medical
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ivr2agent.flows import load_all
from ivr2agent.eleven import Eleven
from scripts.run import AGENT_LLM, HANDOFF_RULE

OUT = Path("out")


def main(flow_id):
    f = next(x for x in load_all() if x["id"] == flow_id)
    agent = json.loads((OUT / flow_id / "agent.json").read_text())
    path = OUT / "demo_agent.json"
    state = json.loads(path.read_text()) if path.exists() else {}
    el = Eleven()
    dests = f["destinations"]
    tool = {"type": "client", "name": "route_call", "expects_response": True, "response_timeout_secs": 10,
            "description": "Send the caller to a destination in the contact center. Call once, after you know where they belong.",
            "parameters": {"type": "object", "required": ["destination", "caller_summary"], "properties": {
                "destination": {"type": "string", "enum": [d["id"] for d in dests],
                                "description": "Where the caller should go. One of: " + "; ".join(f"{d['id']} = {d['label']}" for d in dests)},
                "caller_summary": {"type": "string", "description": "One sentence on what the caller needs, for the person who picks up"}}}}
    state["tool_id"] = el.upsert_tool(state.get("tool_id"), tool)
    conv = {"agent": {"first_message": agent["first_message"], "language": "en",
                      "prompt": {"prompt": agent["system_prompt"] + "\n\n" + HANDOFF_RULE, "llm": AGENT_LLM, "temperature": 0,
                                 "tool_ids": [state["tool_id"]],
                                 "built_in_tools": {"end_call": {"type": "system", "name": "end_call", "description": "",
                                                                 "params": {"system_tool_type": "end_call"}}}}},
            "conversation": {"max_duration_seconds": 180}}
    body = {"name": f"ivr-to-agent: {flow_id} (public demo)", "conversation_config": conv, "tags": ["ivr-to-agent", "demo"],
            "platform_settings": {"auth": {"enable_auth": False, "allowlist": [{"hostname": "pranavgudise.dev"}]},
                                  "call_limits": {"agent_concurrency_limit": 2, "daily_limit": 40}}}
    if state.get("agent_id"):
        el._req("PATCH", f"agents/{state['agent_id']}", body)
    else:
        state["agent_id"] = el._req("POST", "agents/create", body)["agent_id"]
    state.update({"flow": flow_id, "destinations": {d["id"]: d["label"] for d in dests}})
    path.write_text(json.dumps(state, indent=1))
    print("demo agent", state["agent_id"])


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "medical")
