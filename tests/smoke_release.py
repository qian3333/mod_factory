"""Install the wheel in an empty environment and build the bundled example."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import build_opener, ProxyHandler, Request
import zipfile


def main(dist):
    wheel, = Path(dist).resolve().glob("*.whl")
    env = {k: v for k, v in os.environ.items() if not k.startswith("MOD_FACTORY_") and k not in ("PYTHONPATH", "PYTHONHOME")}
    env["PYTHONUTF8"] = "1"
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        def run(*args):
            return subprocess.check_output(args, cwd=root, env=env, text=True, encoding="utf-8", timeout=120)

        venv = root / "venv"
        run(sys.executable, "-m", "venv", str(venv))
        binaries = venv / ("Scripts" if os.name == "nt" else "bin")
        python = binaries / ("python.exe" if os.name == "nt" else "python")
        run(python, "-m", "pip", "--disable-pip-version-check", "install", "--no-index", "--no-deps", str(wheel))
        cli = binaries / ("mod-factory.exe" if os.name == "nt" else "mod-factory")
        args = [cli, "--workspace", str(root / "data"), "--knowledge", "skills-only"]
        assert "Skeleton" in run(*args, "modules", "--module", "enemy")
        demo = json.loads(run(*args, "demo"))
        release = demo["release"]
        archive = Path(demo["project"]) / release["zip"]
        assert demo["status"] == "built" and release["checks"] == {"static": "passed", "game": "pending"}
        assert hashlib.sha256(archive.read_bytes()).hexdigest() == release["sha256"]
        with zipfile.ZipFile(archive) as z:
            areas = json.loads(z.read("[FTM] Example.Cavern/content.json"))["Monster_Spawn_Settings"]["Areas"]
            assert {a["MonsterTypes"][0]["MonsterName"] for a in areas} == {"skeleton", "bat"}
        server = subprocess.Popen([*args, "workbench", "--port", "0"], env=env, cwd=root,
                                  stdout=subprocess.PIPE, text=True, encoding="utf-8")
        try:
            url = server.stdout.readline().strip().split()[-1]
            assert url.startswith("http://127.0.0.1:")
            client = build_opener(ProxyHandler({}))
            for page in ("", "app.js", "style.css", "farm.jpg", "media/four-legged-fish.png"):
                with client.open(url + page, timeout=10) as response:
                    assert response.status == 200 and response.read()
            with client.open(url + "api/bootstrap", timeout=10) as response:
                data = json.load(response)
                assert len(data["modules"]) == 34 and not data["settings"]["ready"] and len(data["projects"]) == 1
            hello = Request(url + "api/projects", json.dumps({"request": "你好"}).encode(),
                            {"Content-Type": "application/json", "X-Workbench": "local"})
            with client.open(hello, timeout=10) as response:
                assert json.load(response)["status"] == "collecting"
            with client.open(url + "api/drafts", timeout=10) as response:
                assert json.load(response)[0]["title"] == "你好"
        finally:
            server.terminate()
            server.wait(timeout=15)
            server.stdout.close()
    print("Installed wheel, verified the local workbench, and built the offline cavern.")


if __name__ == "__main__":
    main(sys.argv[1])
