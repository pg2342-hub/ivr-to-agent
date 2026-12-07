"""Write the agent's conversation layer (system prompt + first message) from a routing contract.
The routing contract and the tests come from code; Claude only writes how the agent talks."""
import json
import anthropic

MODEL = "claude-opus-5-5"

INSTRUCTIONS = """You are migrating a legacy phone menu (an Amazon Connect contact flow) to a voice agent on ElevenLabs Agents.
You get a routing contract extracted from the old flow: what the business says, the menu options, where each option ends up,
what the caller was asked to key in, and what happens when a caller presses nothing or a wrong key.

Write the voice agent's system prompt and first message. Rules:
- Callers describe their need in their own words. The agent works out which destination fits and calls the route_call tool
  with that destination id. It never reads out a numbered menu or asks callers to press keys.
- Keep every routing outcome the old flow had: one destination per outcome, and nothing new. If the old flow ends a branch
  with a message and a hang-up (for example a line that is closed), the agent still routes there with route_call; the
  contact center plays the closing message.
- If the old flow asked the caller to key in a value before routing (an ID, a personal number), the agent asks for it by voice,
  reads it back once, and passes it in route_call.
- If a business-system check decides the outcome (a tool result), call that tool first and route on its result.
- Ask at most one clarifying question when the need is unclear. If the caller's need fits no destination, say plainly what
  the line can help with. Follow the old flow's documented behavior for unmatched callers: if the contract says unmatched callers
  were sent to a specific destination, route there after one clarifying question; otherwise do not route and end the call politely
  with the end_call tool.
- route_call is the transfer. Call it once. Right after it, say one short line and call end_call in the same turn, so the
  caller is handed to the team and the agent's part of the call is over. Never tell the agent to stay on the line after routing.
- When two destinations overlap and the old flow has no rule for which wins, do not invent a priority rule. Route by what the
  caller needs done; if that is still unclear, ask one question about the need itself. List the overlap in migration_notes.
- Spoken style: short sentences, no lists, no markdown, no reading of IDs or tool names aloud.
- Use only facts from the contract. Do not invent hours, phone numbers, policies or names.
Return JSON matching the schema."""

SCHEMA = {
    "type": "object",
    "properties": {
        "first_message": {"type": "string"},
        "system_prompt": {"type": "string"},
        "migration_notes": {"type": "array", "items": {"type": "string"},
                            "description": "Behaviors in the old flow a deployment owner should confirm before go-live"},
    },
    "required": ["first_message", "system_prompt", "migration_notes"],
    "additionalProperties": False,
}


def write_agent(contract, dests, refs, tools, business, fix_notes=None, client=None):
    client = client or anthropic.Anthropic()
    payload = {
        "business": business,
        "menus": [{"text": m["text"], "options": m["options"], "reached_by": m["path"]} for m in contract["menus"]],
        "destinations": [{"id": d["id"], "what_it_covers": d["label"], "old_flow_path": d["path"],
                          "old_ending": d["kind"], "old_last_line": d["closing"]} for d in dests],
        "reference_types": refs,
        "keyed_inputs": [x["prompt"] for x in contract["captures"]],
        "unmatched_callers": contract["unmatched_input"],
        "business_system_tools": tools,
    }
    user = "Routing contract:\n" + json.dumps(payload, indent=1)
    if fix_notes:
        user += "\n\nTest failures from the last run to fix (change the prompt, not the contract):\n" + json.dumps(fix_notes, indent=1)
    resp = client.messages.create(
        model=MODEL, max_tokens=16000,
        system=[{"type": "text", "text": INSTRUCTIONS, "cache_control": {"type": "ephemeral"}}],
        thinking={"type": "adaptive"}, output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": user}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("refusal")
    text = next(b.text for b in resp.content if b.type == "text")
    out = json.loads(text)
    out["usage"] = {"input": resp.usage.input_tokens, "output": resp.usage.output_tokens,
                    "cache_read": resp.usage.cache_read_input_tokens or 0}
    return out
