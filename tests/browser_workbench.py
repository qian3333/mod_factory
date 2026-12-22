"""在临时工作区启动本地服务，用浏览器测试需求、素材和打包。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mod_factory import project
from mod_factory.provider import ChatProvider
from mod_factory.runner import read_json, write_json
from mod_factory.workbench import Handler, SAMPLES, Workbench
from mod_factory.hosted import Service
from mod_factory.hosted_http import HostedServer


def offline_reply(self, system, context, event):
    event.update(prompt_tokens=100, completion_tokens=20)
    if not context:
        return '{"ok":true}'
    if "current_tasks" in context:
        if len(context["turns"]) == 1:
            return json.dumps({"question": "你想修改鱼店买价，还是出货价？"})
        assert "买价改成 200 金" in context["turns"][-1]["text"]
        return json.dumps({"changes": [{"task": "willy_stock", "field": "price", "value": 200,
                                       "quote": "买价改成 200 金"}]})
    assert "四条腿鱼" in context["latest"]["text"]
    return json.dumps({"decision": "ready", "target": {"turn": 1, "quote": "四条腿鱼"},
                       "change": {"turn": 1, "quote": "每条 100 金"}})


worker = project.run_worker


def offline_plan(job, timeout):
    if "task" in job:
        return worker(job, timeout)
    write_json(Path(job["directory"]) / "wiki.json", {"mode": "model", "goals": [],
               "lookup_status": "offline", "request": job["request"]})
    return {"status": "succeeded", "plan": read_json(SAMPLES / "project-fish-shop.plan.json")}


def main():
    for key in ("API_KEY", "BASE_URL", "MODEL"):
        os.environ.pop("MOD_FACTORY_" + key, None)
    if "--hosted" in sys.argv:
        os.environ["MOD_FACTORY_KNOWLEDGE"] = "skills-only"
        with tempfile.TemporaryDirectory() as folder, patch.object(ChatProvider, "_send", offline_reply), \
                patch.object(project, "run_worker", offline_plan):
            service = Service(Path(folder) / "hosted-data", model=("http://localhost:1/v1", "offline", None))
            codes = [service.store.account(user)[1] for user in ("alice", "bob")]
            with service.running(), HostedServer(service) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    subprocess.run(["node", "tests/browser_hosted.cjs", server.origin + "/"],
                                   input=json.dumps(codes).encode(), cwd=ROOT, timeout=110, check=True)
                finally:
                    server.shutdown()
                    thread.join()
        return
    with tempfile.TemporaryDirectory() as folder, patch.object(ChatProvider, "_send", offline_reply), \
            patch.object(project, "run_worker", offline_plan), ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        root = Path(folder)
        server.app = Workbench(root / "projects", root / "config.json")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            subprocess.run(["node", "tests/browser_workbench.cjs", f"http://127.0.0.1:{server.server_port}/"],
                           cwd=ROOT, timeout=100, check=True)
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
