# ivr-to-agent

Turns an Amazon Connect contact flow (the JSON export of a phone IVR) into an ElevenLabs voice agent, then proves the new agent sends callers to the same places the old menu did.

1. **Read the old flow.** `ivr2agent/contract.py` walks the flow JSON and pulls out every menu, every key press, every place a call can end, and what happens when a caller says nothing or presses the wrong key.
2. **Write the routing contract in code.** Each old outcome becomes a destination the agent can route to, and each one gets a test. No model touches this step, so the answer key can't drift.
3. **Write the agent.** Claude writes the system prompt and first message from the contract, plus migration notes on anything the old flow did that a voice agent should handle differently.
4. **Test it on ElevenLabs.** One simulation test per old outcome runs on ElevenLabs' own agent testing. A test passes only if the agent's `route_call` tool call lands on the right destination with the right reference, checked in code from the transcript.

Flows come from public AWS sample repos (see `flows.yml` for each source link).

Runs happen in GitHub Actions: edit `runs/request.yml` and push. Results land in `out/`.

## Results

Five Amazon Connect sample flows from public AWS repos (a medical group, an airline, a lender, a field service desk and a bank ID check) give 22 test cases: every key path, both identity check results, and a caller whose need fits no option. A case passes only if, in every one of three runs, the agent calls route_call once with the old menu's destination (and the caller's reference, where the old flow asked for one) and then ends its part of the call before the caller speaks again.

The final pass (v5) kept 22 of 22 cases, 66 of 66 calls, for 9,570 ElevenLabs credits. ElevenLabs' own test judge agreed with the code check on all 66. Earlier passes are in out/runs: v1 kept 16 of 20 before free credits ran out, and v3 kept 15 of 22 once the stricter end-of-call check was added. route_call is a mocked webhook and the simulated calls are text, so speech recognition is not tested.

To run against your own account, delete out/state.json first; it holds this account's agent and test ids.

Demo: https://pranavgudise.dev/ivr-to-agent/ (you can call the migrated medical line from the page; scripts/make_demo_agent.py makes that public copy, with the transfer shown on the page and calls capped at three minutes and 40 a day)
