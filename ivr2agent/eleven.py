"""Thin ElevenLabs Agents REST client: tools, agents, simulation tests, test runs."""
import os, time, json
import requests

BASE = "https://api.elevenlabs.io/v1/convai"


class Eleven:
    def __init__(self, key=None):
        self.s = requests.Session()
        self.s.headers.update({"xi-api-key": key or os.environ["ELEVENLABS_API_KEY"], "Content-Type": "application/json"})

    def _req(self, method, path, body=None):
        for attempt in range(4):
            r = self.s.request(method, f"{BASE}/{path}", data=json.dumps(body) if body is not None else None, timeout=60)
            if r.status_code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(2 ** attempt * 3)
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"{method} {path} -> {r.status_code}: {r.text[:800]}")
            return r.json() if r.text else {}

    # tools
    def upsert_tool(self, tool_id, config, mocks=None):
        body = {"tool_config": config}
        if mocks:
            body["response_mocks"] = mocks
        if tool_id:
            return self._req("PATCH", f"tools/{tool_id}", body)["id"]
        return self._req("POST", "tools", body)["id"]

    # agents
    def upsert_agent(self, agent_id, name, conversation_config):
        body = {"name": name, "conversation_config": conversation_config, "tags": ["ivr-to-agent"]}
        if agent_id:
            self._req("PATCH", f"agents/{agent_id}", body)
            return agent_id
        return self._req("POST", "agents/create", body)["agent_id"]

    # tests
    def upsert_test(self, test_id, body):
        if test_id:
            self._req("PUT", f"agent-testing/{test_id}", body)
            return test_id
        return self._req("POST", "agent-testing/create", body)["id"]

    def run_tests(self, agent_id, test_ids, repeat=None, name=None):
        body = {"tests": [{"test_id": t} for t in test_ids]}
        if repeat and repeat > 1:
            body["repeat_count"] = repeat
        if name:
            body["name"] = name
        return self._req("POST", f"agents/{agent_id}/run-tests", body)["id"]

    def wait_invocation(self, inv_id, timeout=1800):
        t0 = time.time()
        while True:
            inv = self._req("GET", f"test-invocations/{inv_id}")
            runs = inv.get("test_runs") or []
            if runs and all(r.get("status") != "pending" for r in runs):
                return inv
            if time.time() - t0 > timeout:
                return inv
            time.sleep(10)
