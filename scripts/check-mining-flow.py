"""Browser acceptance with a local model fixture and a disposable database."""
import json
import os
import socket
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from fastapi.staticfiles import StaticFiles

from quant_workbench.config import ROOT, Settings
from quant_workbench.main import create_app


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        assert self.path == "/v1/models"
        body = json.dumps({"data":[{"id":"mining-fixture"}]}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert msg["model"] == "mining-fixture"
        prompt = msg["messages"][-1]["content"]
        assert "短期反弹" in prompt or prompt == "Reply OK."
        proposal = {"name":"合成反转候选","category":"价量","reason":"测试短期下跌后反弹的假设",
                    "expression":{"op":"reversal","window":5}}
        body = json.dumps({"choices":[{"message":{"content":json.dumps([proposal],ensure_ascii=False)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self,*args):
        pass


def main():
    with tempfile.TemporaryDirectory(dir=ROOT/"var") as tmp, socket.socket() as listener, ThreadingHTTPServer(("127.0.0.1",0),Fixture) as model:
        url = "sqlite:///"+(Path(tmp)/"test.db").as_posix()
        cfg = Config(str(ROOT/"backend/alembic.ini"))
        cfg.set_main_option("script_location",str(ROOT/"backend/migrations"))
        cfg.attributes["database_url"]=url
        command.upgrade(cfg,"head")
        from sqlalchemy import create_engine
        from quant_workbench.infrastructure.datasets import DatasetRepository
        from quant_workbench.data.contracts import SyntheticSpec
        from quant_workbench.data.synthetic import generate
        engine = create_engine(url)
        try:
            DatasetRepository(engine).save(generate(SyntheticSpec(seed=17,sessions=24,instruments=4)))
        finally:
            engine.dispose()
        settings = Settings(_env_file=None, database_url=url, ai_model="", ai_api_key="", ai_endpoint="")
        app = create_app(settings)
        app.mount("/",StaticFiles(directory=ROOT/"frontend/dist",html=True))
        from quant_workbench.api.auth import ORIGINS
        listener.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        ORIGINS.add(origin)  # Ephemeral port in this disposable test process only.
        serving = threading.Thread(target=model.serve_forever)
        serving.start()
        server = uvicorn.Server(uvicorn.Config(app,log_level="warning"))
        thread = threading.Thread(target=server.run,kwargs={"sockets":[listener]})
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.1)
            env = dict(os.environ,NODE_PATH=str(ROOT/"var/browser-acceptance/node_modules"),TEMP=tmp,TMP=tmp)
            subprocess.run(["node",str(ROOT/"scripts/mining-flow.cjs"),f"http://127.0.0.1:{model.server_port}/v1",origin],env=env,check=True,timeout=150)
        finally:
            server.should_exit=True
            thread.join()
            model.shutdown()
            serving.join()


if __name__=="__main__":
    main()
