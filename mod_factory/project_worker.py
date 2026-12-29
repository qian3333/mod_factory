"""在独立进程中执行一次项目规划或模块尝试。"""
import json
import sys
from pathlib import Path

from .content import check_candidate
from . import guidance, setting_sources
from .gameplay_conditions import Target
from .intent import PROJECT_PRICE_FIELDS, check_project_prices
from .modules import MODULES, item, recipe
from .modules.world import map_asset_errors, map_planning_context, map_point_errors
from .project_pause import PauseSignal, RequestPaused
from .project_plan import checked_assignments, contract, needs_dll, normalize_project_plan, prefer_uploaded_icon
from .project_story import GROUP_LABELS, npc_request_issues
from .relations import identity_issues, validate_links
from .staged_planning import needs_stages, plan_stages
from .provider import ChatProvider, ProviderError
from .paths import knowledge_mode
from .runner import GameplayAudit, Run, RunError, blocking_question, interpret, json_text, review_guidance, sha256, write_json


class ProjectProvider(ChatProvider):
    retry_network = True


class Planner:
    KEY = "project"
    PROMPTS = {}


def routed_prices(run, intent, evidence, answers):
    goals = evidence["goals"]
    active = {g["id"] for g in goals if g["kind"] == "implement" and g["module"] in PROJECT_PRICE_FIELDS}
    changed = {g["id"] for g in goals if g["id"] in active and g.get("review_action") == "rematch"}
    kept = [p for p in intent["prices"] if p["entry"] in active - changed]
    if not changed:
        return kept
    targets = [{k: g[k] for k in ("id", "quote", "meaning", "module")} for g in goals if g["id"] in changed]

    def issues(result):
        if not isinstance(result, dict) or set(result) != {"prices"} or not isinstance(result["prices"], list):
            return ["请返回仅含 prices 数组的对象。"]
        for price in result["prices"]:
            if not isinstance(price, dict) or not isinstance(price.get("entry"), str) or price["entry"] not in changed:
                return ["本轮只复核改选模块或 Skill 的目标。entry 须为 targets 中的编号。"]
        return check_project_prices([*kept, *result["prices"]], goals, evidence["request"])

    result = run.ask("project-prices", {"request": evidence["request"], "targets": targets, "answers": answers,
                     "requirements": intent["requirements"], "kept": kept, "price_fields": PROJECT_PRICE_FIELDS}, issues)
    return [*kept, *result["prices"]]


def planning_maps(job):
    grids = {}
    by_digest = {}
    for alias, digest in job["assets"].items():
        if digest not in by_digest:
            path = Path(job["root"]) / "assets" / digest
            by_digest[digest] = None
            if not path.is_file() or path.stat().st_size > 2_000_000:
                continue
            data = path.read_bytes()
            if sha256(data) == digest:
                by_digest[digest] = map_planning_context(data)
        if by_digest[digest] is not None:
            grids[alias] = by_digest[digest]
    return grids


def plan_project(job, directory, provider):
    # 只在当前项目的同一版规划内复用，素材、模型或知识模式变化时重新请求。
    scope = None
    if "revision" in job:
        scope = (job["revision"], job["assets"], knowledge_mode(), provider.model, provider.url)
        if getattr(provider, "disable_thinking", False):
            scope += ("thinking_disabled",)
    run = Run(directory, provider, job["retries"], Planner, resume_scope=scope)
    request = job["request"]
    inputs = {"request": request, "assets": list(job["assets"]), "group_kinds": GROUP_LABELS, "answers": job.get("answers", [])}
    available = MODULES
    if job.get("account_scope"):
        available = {k: m for k, m in MODULES.items() if not needs_dll(m)}
        inputs["unavailable_modules"] = {k: "此模块依赖 DLL，仅本地工作台支持。请标记为未覆盖。"
                                         for k in MODULES if k not in available}
    intent = interpret(run, request, available, inputs, directory)
    evidence = review_guidance(directory, request, intent["goals"], run, modules=available, constraints=intent["requirements"],
                               context={"answers": inputs["answers"]})
    question = blocking_question(evidence)
    if question:
        return {"question": question}
    prices = routed_prices(run, intent, evidence, inputs["answers"])
    evidence["prices"] = prices
    write_json(directory / "wiki.json", evidence)
    routed = {**guidance.planning_intent(intent, evidence), "prices": prices}
    facts = setting_sources.routed_facts(intent, evidence, prices, enforce=True)
    routed["settings"] = [f for f in facts if f["field"] not in ("price", "sell_price", "shop_price")]
    audit = GameplayAudit(run, directory, evidence, available, intent["requirements"], {"answers": inputs["answers"]})
    source_report = None

    def issues(result):
        nonlocal source_report
        if isinstance(result, dict) and set(result) == {"question"}:
            question = result["question"]
            return [] if isinstance(question, str) and 0 < len(question.strip()) <= 500 else ["请写明需要补充的问题。"]
        try:
            normalize_project_plan(result, evidence)
            nodes = checked_assignments(result, request, job["mod_id"])
            prefer_uploaded_icon(result["tasks"], job["assets"], request)
        except (ValueError, KeyError, TypeError) as error:
            return [str(error)]
        if any(node.module.KEY not in available for node in nodes):
            return ["当前工作台不支持依赖 DLL 的模块。请将相关要求列为未覆盖。"]
        scope_errors = guidance.project_scope_issues(evidence, nodes, result["uncovered"], prices)
        if scope_errors:
            return scope_errors
        targets = []
        assigned = set()
        for node in nodes:
            scope = guidance.for_task(evidence, node.module.KEY, node.goals, node.goal_ids)
            goals = {g["id"] for g in scope["goals"] if g["kind"] == "implement"}
            assigned.update(goals)
            targets.append(Target(node.key, node.module.KEY, node.spec, goals, game_id=node.pack.get("entry_id")))
        uncovered = {g["id"] for g in evidence["goals"] if g["kind"] == "implement"} - assigned
        links, errors = validate_links(intent.get("relations", ()), result["tasks"], nodes,
                                      {t.key: t.goals for t in targets})
        quotes = {t.key: [g["quote"] for g in evidence["goals"] if g["id"] in t.goals] for t in targets}
        errors.extend(identity_issues(nodes, quotes))
        errors.extend(npc_request_issues(nodes, result.get("groups", ()), request))
        errors.extend(audit.validate(targets, uncovered, result.get("groups", ())))
        errors.extend(planned_map_errors(nodes, maps))
        if errors:
            return errors
        source_report, errors = setting_sources.build_report(targets, facts, audit.summary())
        if links and not errors:
            evidence["relations"] = links
        return errors

    active = [g for g in evidence["goals"] if g["decision"] in ("accept", "skill_only")]
    chosen = {g["module"]: available[g["module"]] for g in active}
    maps = planning_maps(job) if {"map", "dungeon"} & chosen.keys() else {}
    context = {**inputs, "intent": routed, "gameplay_conditions": audit.expectations(),
               **({"map_tiles": maps} if maps else {})}
    if needs_stages(active):
        proposal = plan_stages(run, context, chosen, evidence, job["mod_id"], issues)
    else:
        skills = dict.fromkeys(n for m in chosen.values() for n in m.CORE_SKILLS)
        skills.update((s["id"], None) for s in guidance.skill_matches(active))
        proposal = run.ask("project-plan", {**context, "modules": {k: contract(m) for k, m in chosen.items()}},
                           issues, skills, evidence=evidence)
    if "question" in proposal:
        audit.awaiting_plan()
    else:
        write_json(directory / "setting-sources.json", source_report)
    evidence["gameplay_conditions"] = audit.summary()
    write_json(directory / "wiki.json", evidence)
    return proposal


def map_references(node, nodes):
    spec = node.spec
    for parent in nodes:
        if parent.key not in node.depends or parent.module.KEY not in ("map", "dungeon"):
            continue
        location = parent.pack["entry_id"]
        stands, tiles = [], []
        if node.module.KEY == "npc":
            if spec.get("home_location") == location:
                stands.append((spec["home_x"], spec["home_y"]))
            stands.extend((s["x"], s["y"]) for r in spec.get("routes", ()) for s in r["stops"] if s["location"] == location)
        elif node.module.KEY in ("event", "festival") and spec["location"] == location:
            stands = [(spec["x"], spec["y"]), *((m["x"], m["y"]) for m in spec.get("cast", ()))]
            if "guest" in spec:
                stands.append((spec["guest_x"], spec["guest_y"]))
        elif node.module.KEY == "quest":
            if spec.get("meeting_location") == location:
                stands.extend((spec["meeting_x"], spec["meeting_y"] + dy) for dy in (0, 1))
            if spec.get("kind") == "lost" and spec["destination"] == location:
                stands.append((spec["find_x"], spec["find_y"]))
        elif node.module.KEY == "interaction" and spec["location"] == location:
            tiles = [(spec["x"], spec["y"])]
        elif node.module.KEY == "enemy" and spec["location"] == location:
            stands = [(spec["spawn_x"], spec["spawn_y"])]
        if stands or tiles:
            yield parent, stands, tiles


def planned_map_errors(nodes, maps):
    errors = []
    if not maps:
        return errors
    map_errors = {}
    for node in nodes:
        if node.module.KEY in ("map", "dungeon") and node.bindings["map"] in maps:
            grid = maps[node.bindings["map"]]
            stands = [(node.spec["spawn_x"], node.spec["spawn_y"])] if node.module.KEY == "dungeon" else []
            map_errors[node.key] = map_point_errors(node.spec, grid, stands=stands)
            errors.extend(f"{node.key}：{msg}" for msg in map_errors[node.key])
    for node in nodes:
        for parent, stands, tiles in map_references(node, nodes):
            grid = maps.get(parent.bindings["map"])
            if grid is not None:
                messages = map_point_errors(parent.spec, grid, stands=stands, interactions=tiles)
                errors.extend(f"{node.key} 使用地图 {parent.key}：{msg}" for msg in messages if msg not in map_errors[parent.key])
    return errors


def location_errors(job, node, nodes):
    for parent, stands, tiles in map_references(node, nodes):
        digest = job["assets"][parent.bindings["map"]]
        data = (Path(job["root"]) / "assets" / digest).read_bytes()
        if sha256(data) != digest:
            raise ValueError(f"{parent.key} 地图素材哈希不符。")
        errors = map_asset_errors(parent.spec, {"assets/map.tmx": data}, stands=stands, interactions=tiles)
        if errors:
            return [f"{node.key} 使用地图 {parent.key} 时出错。", *errors]
    return []


def build_fragment(job, directory, provider=None):
    nodes = checked_assignments(job["plan"], job["request"], job["mod_id"])
    node = next(n for n in nodes if n.key == job["task"])
    module, spec, pack = node.module, node.spec, node.pack
    if job.get("account_scope") and needs_dll(module):
        raise ValueError("托管工作台不支持依赖 DLL 的模块。")
    skills = list(module.CORE_SKILLS)
    if module is item and spec["shop_id"]:
        skills.append("stardew-shops")
    if "guidance" in job:
        evidence = job["guidance"]
        if knowledge_mode() == "skills-only" and any(g.get("sources") for g in evidence["goals"]):
            return {"status": "waiting_input", "message": "此任务的旧方案引用了 Wiki 原文。请在仅使用 Skill 的模式下按原需求新建项目。"}
        write_json(directory / "wiki.json", evidence)
    else:
        # 手工或旧分工保留资料记录。编译器只读取既定方案和已校验的素材。
        matches = [{"id": name, "reason": "由已确定的模块方案指定。"} for name in skills]
        goals = [{"quote": q, "meaning": q, "module": module.KEY, "kind": "implement", "skills": matches, "query": ""}
                 for q in node.goals]
        evidence = review_guidance(directory, "\n".join(node.goals), goals, mode=job.get("guidance_mode", "saved_plan"))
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
    if hasattr(module, "ASSETS"):
        inputs = {module.ASSETS[slot].filename: assets[path] for slot, path in node.asset_paths().items()}
        errors = module.validate_assets(spec, inputs) or location_errors(job, node, nodes)
        if errors:
            return {"status": "waiting_input", "message": " ".join(errors)}
    if provider is None:
        candidate = node.compile()
    else:
        context = {"identity": pack, module.PLAN_KEY: spec, **module.PLAN_CONTEXT}
        if module is recipe and spec["output_id"] not in recipe.OBJECTS:
            context["project_output"] = spec["output_id"]
        skills.extend(s["id"] for s in guidance.skill_matches(evidence["goals"]))
        run = Run(directory, provider, job["retries"], module)
        candidate = run.ask("author", context, lambda result: check_candidate(module, result, spec, pack),
                            dict.fromkeys(["content-patcher", *skills]), evidence=evidence)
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
    if "account_scope" in job:
        from .workbench_limits import account_scope
        account_scope.set(job["account_scope"])
    directory = Path(job["directory"])
    provider = None
    try:
        if "task" in job:
            if job.get("provider") and "account_scope" not in job:
                provider = ProjectProvider(**job["provider"])
            result = build_fragment(job, directory, provider)
        else:
            provider = ProjectProvider(**job["provider"])
            if "pause_token" in job:
                provider.pause_check = PauseSignal(job["root"], job["pause_token"]).check
            result = {"status": "succeeded", "plan": plan_project(job, directory, provider)}
    except RequestPaused as error:
        result = {"status": "paused", "message": str(error)}
    except ProviderError as error:
        result = {"status": "failed", **error.failure()}
    except OSError as error:
        result = {"status": "failed", "kind": "storage", "message": str(error)}
    except Exception as error:
        result = {"status": "failed", "kind": type(error).__name__, "message": str(error)}
    if provider and provider.events:
        result["requests"] = provider.events
    sys.stdout.buffer.write(json_text(result).encode("utf-8"))


if __name__ == "__main__":
    main()
