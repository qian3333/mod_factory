"""可重复运行三个真实项目。默认只复查指定目录的历史结果。"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile, BadZipFile


ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "examples/playtests"
CASES = {
    "fish": (SAMPLES / "requests/07-fish-shop.txt").read_text(encoding="utf-8").strip(),
    "prices": "威利的鱼店出售木材，买价100金。威利的鱼店出售石头，买价100金。",
    "enemy": "在边远森林 13,9 刷一只骷髅，生命值45。",
}


def judge(case, folder, state):
    if state["request"] != CASES[case] or state["status"] != "built":
        return "需求不同或未完成构建"
    release = state["release"]
    path = (folder / release["zip"]).resolve()
    if path.parent != (folder / "releases").resolve() or hashlib.sha256(path.read_bytes()).hexdigest() != release["sha256"]:
        return "发布包路径或摘要错误"
    with ZipFile(path) as archive:
        mod = state["mod_id"]
        if case == "enemy":
            ftm = json.loads(archive.read(f"[FTM] {mod}/content.json"))
            areas = ftm["Monster_Spawn_Settings"]["Areas"]
            area, = areas
            foe, = area["MonsterTypes"]
            ok = (area["MapName"] == "Backwoods" and area["IncludeCoordinates"] == ["13,9/13,9"]
                  and foe["MonsterName"] == "skeleton" and foe["Settings"]["HP"] == 45)
            return "" if ok else "怪物、生命值或出生点错误"
        edits = json.loads(archive.read(f"[CP] {mod}/content.json"))["Changes"]
        stock = [(s["ItemId"], s["Price"]) for p in edits if p["Target"] == "Data/Shops"
                 and p.get("TargetField") == ["FishShop", "Items"] for s in p["Entries"].values()]
        if case == "prices":
            return "" if sorted(stock) == [("(O)388", 100), ("(O)390", 100)] else "木材或石头的售价错误"
        fish, = [k for p in edits if p["Target"] == "Data/Objects" for k, row in p["Entries"].items()
                 if row["Type"] == "Fish" and row["DisplayName"] == "四条腿鱼" and row["Price"] == 40]
        spots = [row["ItemId"] for p in edits if p["Target"] == "Data/Locations" and p.get("TargetField") == ["Beach", "Fish"]
                 for row in p["Entries"].values() if row["Season"] == "Summer" and row["Chance"] == 0.4]
        return "" if stock == [("(O)" + fish, 100)] and spots == ["(O)" + fish] else "钓获地点、商品或售价错误"


def evaluate(folder, key):
    try:
        state = json.loads((folder / "project.json").read_text(encoding="utf-8"))
        calls = [event for task in (state["planner"], *state["tasks"].values())
                 for attempt in task.get("attempts", []) for event in attempt.get("requests", [])]
        result = {"case": key, "models": sorted(set(c["model"] for c in calls)), "calls": len(calls),
                  "repairs": sum(c["status"] == "validation_failed" for c in calls),
                  "elapsed_ms": sum(c["elapsed_ms"] for c in calls), "status": state["status"]}
        if calls and all("total_tokens" in c for c in calls):
            result["tokens"] = sum(c["total_tokens"] for c in calls)
        result["issue"] = judge(key, folder, state)
        return result
    except (KeyError, ValueError, TypeError, BadZipFile, OSError) as error:
        return {"case": key, "issue": f"无法核对预期产物。{error}"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--live", action="store_true", help="调用已配置的模型服务。可能产生费用。")
    parser.add_argument("--model", help="覆盖本次测试的模型名")
    args = parser.parse_args()
    base = args.directory.resolve()
    if args.live:
        base.mkdir(parents=True, exist_ok=False)
    results = []
    for key, request in CASES.items():
        folder = base / key
        if args.live:
            cmd = [sys.executable, "-B", "-X", "utf8", "-m", "mod_factory", "--knowledge", "skills-only",
                   "project", "new", "--project", str(folder), "--request", request, "--mod-id", "Regression." + key]
            if args.model:
                cmd.extend(["--model", args.model])
            if key == "fish":
                cmd.extend(["--asset", "icon=" + str(SAMPLES / "assets/four-legged-fish.png")])
            # Windows 上 NUL 可能被视为交互终端。关闭输入管道，防止密钥提示阻塞自动测试。
            subprocess.run(cmd, cwd=ROOT, input=b"", stdout=subprocess.DEVNULL, check=False)
        results.append(evaluate(folder, key))
        if args.live and (folder / "project.json").is_file():
            state = json.loads((folder / "project.json").read_text(encoding="utf-8"))
            if state.get("service_error"):
                break
    passed = sum(not r["issue"] for r in results)
    report = json.dumps({"passed": passed, "total": len(CASES), "results": results}, ensure_ascii=False, indent=2)
    if args.live:
        (base / "regression.json").write_text(report + "\n", encoding="utf-8")
    print(report)
    return int(passed != len(CASES))


if __name__ == "__main__":
    raise SystemExit(main())
