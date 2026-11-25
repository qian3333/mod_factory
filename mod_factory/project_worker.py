"""在独立进程中执行一次项目规划或模块尝试。"""
import json
import sys
import time
from datetime import timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from .content import check_candidate
from .modules import MODULES, item, recipe
from .project_plan import checked_assignments, contract
from .provider import ChatProvider, ProviderError
from .runner import Run, RunError, json_text, sha256, write_json


def retry_delay(value):
    if value:
        try:
            return max(0, int(value))
        except ValueError:
            try:
                date = parsedate_to_datetime(value)
                return max(0, date.replace(tzinfo=date.tzinfo or timezone.utc).timestamp() - time.time())
            except (TypeError, ValueError, OverflowError):
                pass
    return 1


class ProjectProvider(ChatProvider):
    def complete(self, system, context):
        try:
            return super().complete(system, context)
        except ProviderError as error:
            delay = retry_delay(error.retry_after)
            if error.kind != "temporary" or delay > 5:
                raise
            time.sleep(delay)
        return super().complete(system, context)


class Planner:
    KEY = "project"
    PROMPTS = {}


def plan_project(job, directory, provider):
    def issues(result):
        if isinstance(result, dict) and set(result) == {"question"}:
            question = result["question"]
            return [] if isinstance(question, str) and 0 < len(question.strip()) <= 500 else ["请写明需要补充的问题。"]
        try:
            checked_assignments(result, job["request"], job["mod_id"])
        except (ValueError, KeyError, TypeError) as error:
            return [str(error)]
        return []

    run = Run(directory, provider, job["retries"], Planner)
    return run.ask("project-plan", {"request": job["request"], "assets": list(job["assets"]),
                   "modules": {key: contract(m) for key, m in MODULES.items()}}, issues)


def build_fragment(job, directory, provider):
    nodes = checked_assignments(job["plan"], job["request"], job["mod_id"])
    node = next(n for n in nodes if n.key == job["task"])
    module, spec, pack = node.module, node.spec, node.pack
    assets = {}
    for slot, path in node.asset_paths().items():
        alias = node.bindings[slot]
        digest = job["assets"][alias]
        data = (Path(job["root"]) / "assets" / digest).read_bytes()
        if sha256(data) != digest:
            raise ValueError(f"项目素材 {alias} 的哈希不符，请重新导入。")
        try:
            if hasattr(module, "ASSETS"):
                module.ASSETS[slot].validate(data)
            else:
                module.validate_asset(data)
        except ValueError as error:
            return {"status": "waiting_input", "message": f"{alias} ({slot}): {error}"}
        assets[path] = data
    if hasattr(module, "compile"):
        errors = module.validate_assets(spec, assets)
        if errors:
            return {"status": "waiting_input", "message": " ".join(errors)}
        candidate = module.compile(spec, pack)
    else:
        context = {"identity": pack, module.PLAN_KEY: spec, **module.PLAN_CONTEXT}
        skills = ["content-patcher", *module.CORE_SKILLS]
        if module is item and spec["shop_id"]:
            skills.append("stardew-shops")
        if module is recipe and spec["output_id"] not in recipe.OBJECTS:
            context["project_output"] = spec["output_id"]
        run = Run(directory, provider, job["retries"], module)
        candidate = run.ask("author", context, lambda result: check_candidate(module, result, spec, pack), skills)
    issues = check_candidate(module, candidate, spec, pack)
    if issues:
        raise RunError(" ".join(issues))
    for name, value in node.generated().items():
        assets[name] = json_text(value).encode("utf-8")
    main = f"[CP] {pack['mod_id']}/"
    files = {main + name: data for name, data in assets.items()}
    for name, value in node.companions().items():
        files[name] = assets[value] if isinstance(value, str) else json_text(value).encode("utf-8")
    for name, data in files.items():
        dest = directory / "files" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    fragment = {"changes": candidate["content"]["Changes"],
                "files": {name: sha256(data) for name, data in files.items()}}
    write_json(directory / "fragment.json", fragment)
    return {"status": "succeeded", "digest": sha256((directory / "fragment.json").read_bytes())}


def main():
    job = json.loads(sys.stdin.buffer.read())
    directory = Path(job["directory"])
    try:
        provider = ProjectProvider(**job["provider"]) if job.get("provider") else None
        if "task" in job:
            result = build_fragment(job, directory, provider)
        else:
            result = {"status": "succeeded", "plan": plan_project(job, directory, provider)}
    except ProviderError as error:
        result = {"status": "failed", "kind": error.kind, "message": str(error)}
        if error.kind == "temporary":
            result["retry_at"] = time.time() + retry_delay(error.retry_after)
    except OSError as error:
        result = {"status": "failed", "kind": "storage", "message": str(error)}
    except Exception as error:
        result = {"status": "failed", "kind": type(error).__name__, "message": str(error)}
    sys.stdout.buffer.write(json_text(result).encode("utf-8"))


if __name__ == "__main__":
    main()
