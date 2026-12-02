import json
import logging
import os
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from time import monotonic, sleep

import pytest
from sqlalchemy import select

from quant_workbench.config import Settings
from quant_workbench.infrastructure.provider_registry import profiles, resolve
from quant_workbench.main import create_app
from test_jobs import setup
from workbench_client import AuthenticatedClient


SERVICES = "/api/v1/ai/services"
JOBS = "/api/v1/mining/jobs"
TOKEN = secrets.token_hex(24)


@pytest.fixture
def server():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def respond(self, body, status=200):
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_GET(self):
            prefix = self.path.split("/")[1]
            if prefix == "ollama":
                assert self.path.endswith("/api/tags")
            else:
                assert self.path.endswith("/models")
            key = "models" if prefix in ("gemini", "ollama", "custom") else "data"
            self.respond({key: [{"name": "model-a"}]})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            protocol = self.path.split("/")[1]
            calls.append((self.path, body))
            if protocol == "slow":
                sleep(1.2)
                try:
                    self.respond({"choices":[{"message":{"content":"ok"}}]})
                except OSError:
                    pass  # The cancelling client closed its connection.
            elif protocol == "gemini":
                assert self.path.endswith("/models/model-a:generateContent")
                assert self.headers["x-goog-api-key"] == TOKEN
                assert body["generationConfig"]["maxOutputTokens"] == 99
                self.respond({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})
            elif protocol == "anthropic":
                assert self.path.endswith("/messages") and self.headers["x-api-key"] == TOKEN
                assert body["max_tokens"] == 99 and body["model"] == "model-a"
                self.respond({"content": [{"type": "text", "text": "ok"}]})
            elif protocol == "ollama":
                assert self.path.endswith("/api/chat") and body["stream"] is False
                assert not self.headers.get("Authorization") and body["options"]["num_predict"] == 99
                self.respond({"message": {"content": "ok"}})
            elif protocol == "custom":
                assert self.path.endswith("/generate") and body["parameters"]["max_tokens"] == 99
                self.respond({"text": "ok"})
            else:
                assert self.path.endswith("/chat/completions") and self.headers["Authorization"] == "Bearer " + TOKEN
                assert body["max_tokens"] == 99
                if protocol == "retry" and len(calls) == 1:
                    return self.respond({}, 503)
                self.respond({"choices": [{"message": {"content": TOKEN if protocol == "reflect" else "ok"}}]})

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
        worker = Thread(target=http.serve_forever)
        worker.start()
        try:
            yield f"http://127.0.0.1:{http.server_port}", calls
        finally:
            http.shutdown()
            worker.join()


@pytest.fixture
def workspace(setup, monkeypatch):
    engine, url, _ = setup
    monkeypatch.setenv("QW_PROVIDER_KEY_TEST", TOKEN)
    app = create_app(Settings(_env_file=None, database_url=url, jobs_enabled=False,
                              ai_endpoint="", ai_model="", ai_api_key=""))
    with AuthenticatedClient(app, base_url="http://localhost") as client:
        headers = {"Origin":"http://localhost:5173", "X-Workbench-Token":client.get("/api/v1/session").json()["token"]}
        def post(path, body):
            response = client.post(path, headers=headers, json=body)
            assert TOKEN not in response.text
            return response
        yield client, post, engine


def config(base, protocol, name):
    return {"name":name, "base":base, "protocol":protocol, "models":["model-a", "model-b"],
            "key_env":"" if protocol == "ollama" else "QW_PROVIDER_KEY_TEST",
            "params":{"max_tokens":99}, "timeout":3, "retries":1}


@pytest.mark.parametrize(("name", "protocol"), [
    ("DeepSeek", "openai"), ("Other compatible API", "openai"), ("Native messages", "anthropic"),
    ("Generate content", "gemini"), ("Local model", "ollama"), ("User gateway", "custom"),
])
def test_discover_and_probe_protocol(workspace, server, name, protocol):
    client, post, _ = workspace
    base, calls = server
    body = config(base+"/"+protocol, protocol, name)
    if name == "DeepSeek":
        hosted = dict(body, base="https://api.deepseek.com", models=[])
        saved = post(SERVICES + "/providers", hosted).json()["id"]
        registered = client.get(SERVICES).json()["providers"]
        assert any(p["id"] == saved and p["base"] == hosted["base"] for p in registered)
        assert post(SERVICES+"/providers/"+saved+"/delete", {}).is_success
    identity = post(SERVICES + "/providers", dict(body, models=[])).json()["id"]
    provider = SERVICES + "/providers/" + identity
    selected = {"provider":identity, "model":"model-a"}
    assert post(provider+"/models", {"provider":identity,"model":""}).json() == {"models":["model-a"]}
    assert post(provider+"/test", selected).status_code == 422
    assert post(provider, body).is_success
    assert post(provider+"/test", selected).json() == {"ok":True}
    assert len(calls) == 1
    assert TOKEN not in client.get(SERVICES).text


def test_bind_switch_isolate_agents_and_delete(workspace, server):
    client, post, engine = workspace
    base, _ = server
    assert client.get(SERVICES).json()["providers"] == []
    assert not client.get("/api/v1/ai/capability").json()["enabled"]
    assert post(JOBS, {"mode":"template","goal":"synthetic template"}).status_code == 201
    proposal = {"name":"Manual","reason":"reversal","category":"test","expression":{"op":"reversal","window":5}}
    assert post(JOBS, {"mode":"manual","goal":"test","proposal":proposal}).status_code == 201
    first = post(SERVICES+"/providers", config(base+"/openai","openai","First")).json()["id"]
    second = post(SERVICES+"/providers", config(base+"/ollama","ollama","Second")).json()["id"]
    a = post(SERVICES+"/agents", {"name":"Lab A","framework":"json-queue"}).json()["id"]
    b = post(SERVICES+"/agents", {"name":"Lab B","framework":"rdagent"}).json()["id"]
    def bind(task, identity, model):
        assert post(SERVICES+"/routes/"+task, {"provider":identity,"model":model}).status_code == 200
    def agent_job(agent):
        return post(JOBS, {"mode":"agent","goal":"synthetic agent","agent_id":agent})
    bind("mining", first, "model-b")
    assert agent_job(a).status_code == 422
    bind("agent:"+a, first, "model-a")
    bind("agent:"+b, second, "model-b")
    for agent, provider, model in [(a, first, "model-a"), (b, second, "model-b")]:
        job = client.get(JOBS+"/"+agent_job(agent).json()["id"]).json()
        binding = job["spec"]["binding"]
        assert (binding["provider"], binding["model"]) == (provider, model)
        backend = resolve(engine, None, "agent:"+agent, binding, frozen=True)
        assert backend.generate("agent prompt") == "ok"
    bind("assistant", first, "model-b")
    prepared = post("/api/v1/ai/requests", {"message":"private prompt"}).json()
    bind("assistant", second, "model-a")
    assert post("/api/v1/ai/requests/"+prepared["id"]+"/approve", {}).status_code == 409
    assert client.get("/api/v1/ai/capability").json()["provider"] == base+"/ollama"
    assert post(SERVICES+"/providers/"+first+"/delete", {}).status_code == 200
    state = client.get(SERVICES).json()
    assert [p["id"] for p in state["providers"]] == [second]
    assert {r["task"] for r in state["routes"]} == {"assistant","agent:"+b}
    assert agent_job(a).status_code == 422
    assert agent_job(b).status_code == 201


def test_registered_json_agent_roundtrip(workspace, server, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from quant_workbench.mining.queue import ResearchQueue, save_json
    from quant_workbench.mining.store import jobs

    client, post, engine = workspace
    base, calls = server
    settings = client.app.state.settings
    settings.rd_spool = tmp_path / "builtin"
    queue = ResearchQueue(engine, settings, rd=True)
    agent = post(SERVICES+"/agents", {"name":"Independent","framework":"json-queue"}).json()["id"]
    provider = post(SERVICES+"/providers", config(base+"/ollama", "ollama", "Local")).json()["id"]
    assert post(SERVICES+"/routes/agent:"+agent, {"provider":provider,"model":"model-b"}).is_success
    job = post(JOBS, {"mode":"agent","agent_id":agent,"goal":"synthetic research"}).json()["id"]
    with engine.begin() as c:
        spec = c.scalar(select(jobs.c.spec).where(jobs.c.id==job))
        c.execute(jobs.update().where(jobs.c.id==job).values(state="running", attempt=1))
    path = tmp_path / "builtin.agents" / agent / (job+"-1")
    candidate = {"name":"Fixture","reason":"reversal","category":"test","expression":{"op":"reversal","window":3}}
    def wait_for(file):
        end = monotonic() + 8
        while not file.is_file() and monotonic() < end:
            sleep(.03)
        assert file.is_file()
    def external_worker():
        wait_for(path/"request-v2.json")
        assert json.loads((path/"request-v2.json").read_text())["model"] == "model-b"
        save_json(path/"model-0.json", {"prompt":"test hypothesis"})
        wait_for(path/"reply-0.json")
        assert json.loads((path/"reply-0.json").read_text()) == {"text":"ok"}
        save_json(path/"proposals.json", {"tool":"propose_factors","items":[candidate],"trace":{"fixture":True}})
    def compute(identity, payload, *, container):
        assert container and identity == job
        return {k:{"context":{},"metrics":{"ic":.2,"coverage":1,"samples":6}} for k in payload["expressions"]}
    monkeypatch.setattr(queue, "compute", compute)
    thread = Thread(target=external_worker)
    thread.start()
    queue.run(SimpleNamespace(id=job,spec=spec,attempt=0))
    thread.join()
    result = client.get(JOBS+"/"+job).json()
    assert result["state"] == "succeeded"
    assert result["trace"]["agent"] == agent and result["trace"]["model_calls"] == 1
    assert any(event["action"]=="tool_call" for event in result["history"])
    assert calls[-1][1]["model"] == "model-b"
    assert (path/"closed.json").is_file() and not settings.rd_spool.exists()


def test_inflight_generation_can_be_cancelled(workspace, server):
    client, post, engine = workspace
    base, calls = server
    provider = post(SERVICES+"/providers", config(base+"/slow", "openai", "Delayed")).json()["id"]
    assert post(SERVICES+"/routes/mining", {"provider":provider, "model":"model-a"}).is_success
    model = resolve(engine, client.app.state.settings, "mining")
    checked = Event()
    def is_active():
        if calls:
            checked.set()
            raise InterruptedError()
    model.check_active = is_active
    with pytest.raises(InterruptedError):
        model.generate("cancel this fixture")
    assert checked.is_set()
    model.check_active = lambda: None
    assert model.generate("allow this slow response") == "ok"


def test_offline_research_models_unconfigured(workspace):
    from types import SimpleNamespace
    from quant_workbench.mining.queue import ResearchQueue
    from quant_workbench.mining.store import jobs

    client, post, engine = workspace
    queue = ResearchQueue(engine, client.app.state.settings)
    if not queue.settings.qlib_python.is_file():
        pytest.skip("requires the separate Qlib runtime")
    proposal = {"name":"Manual","reason":"reversal","category":"test","expression":{"op":"reversal","window":5}}
    for options in [{"mode":"template"}, {"mode":"manual", "proposal":proposal}]:
        job = post(JOBS, dict(options,goal="offline research")).json()["id"]
        with engine.begin() as c:
            spec = c.scalar(select(jobs.c.spec).where(jobs.c.id==job))
            c.execute(jobs.update().where(jobs.c.id==job).values(state="running", attempt=1))
        queue.run(SimpleNamespace(id=job, spec=spec, attempt=0))
        assert client.get(JOBS+"/"+job).json()["state"] == "succeeded"
        item = next(i for i in client.get("/api/v1/mining/factors").json() if i["job_id"]==job)
        output = client.get("/api/v1/mining/factors/"+item["id"]).json()["research_output"]
        assert set(output) == {"hypothesis","expression","financial_logic","result","metrics","suggestions","record_id"}
        assert output["result"]["context"]["source"] == "SYNTHETIC DATA"
        assert output["metrics"]["samples"] > 0


def test_secret_lifecycle_retry_and_redaction(workspace, server, caplog):
    client, post, engine = workspace
    caplog.set_level(logging.INFO)
    base, calls = server
    body = config(base+"/retry", "openai", "Private")
    if os.name == "nt":
        body.update(api_key=TOKEN, key_env="")
    identity = post(SERVICES+"/providers", body).json()["id"]
    path = SERVICES+"/providers/"+identity
    selected = {"provider":identity,"model":"model-a"}
    assert post(path+"/test", selected).json() == {"ok":True}
    assert len(calls) == 2
    with engine.connect() as c:
        row = c.execute(select(profiles)).first()
        assert TOKEN not in str(row.config)
        if os.name == "nt":
            assert row.secret and TOKEN.encode() not in row.secret
    assert client.post(path+"/test", json=selected).status_code == 403
    assert post(path, dict(body, models=["bad model"])).status_code == 422
    if os.name == "nt":
        unchanged = {k:v for k,v in body.items() if k!="api_key"}
        assert post(path, dict(unchanged, base=base+"/elsewhere")).status_code == 422
    assert post(path, dict(body,base=base+"/reflect")).status_code == 200
    assert post(path+"/test", selected).status_code == 502
    assert TOKEN not in client.get(SERVICES).text
    assert TOKEN not in caplog.text
