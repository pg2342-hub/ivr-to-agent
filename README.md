# ivr-to-agent

Turns an Amazon Connect contact flow (the JSON export of a phone IVR) into an ElevenLabs voice agent, then proves the new agent sends callers to the same places the old menu did.

1. **Read the old flow.** `ivr2agent/contract.py` walks the flow JSON and pulls out every menu, every key press, every place a call can end, and what happens when a caller says nothing or presses the wrong key.
2. **Write the routing contract in code.** Each old outcome becomes a destination the agent can route to, and each one gets a test. No model touches this step, so the answer key can't drift.
3. **Write the agent.** Claude writes the system prompt and first message from the contract, plus migration notes on anything the old flow did that a voice agent should handle differently.
4. **Test it on ElevenLabs.** One simulation test per old outcome runs on ElevenLabs' own agent testing. A test passes only if the agent's `route_call` tool call lands on the right destination with the right reference, checked in code from the transcript.

Flows come from public AWS sample repos (see `flows.yml` for each source link).

Runs happen in GitHub Actions: edit `runs/request.yml` and push. Results land in `out/`.

## Results

Five real flows (a medical group, an airline, a lender, a field service desk and a bank ID check), 22 old outcomes, three runs each: 21 of 22 outcomes kept in every run, 65 of 66 simulated calls routed right. The miss is on the lender line, where "a payment on my auto loan" fits two old options and the old menu has no rule for it, so that agent waits on a business decision. ElevenLabs' own test judge agreed with the code check on all 66 calls. The final pass used 14,776 ElevenLabs credits.

Demo: https://pranavgudise.dev/ivr-to-agent/
