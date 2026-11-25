import difflib
import hashlib
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from .content import check_candidate, check_plan, valid_mod_id
from .icons import placeholder, render_icon
from .intent import check_intent, merge_price_requirements
from .modules import item, report_module
from .provider import model_json, ProviderError, strict_json
from .skill_catalog import describe_skills


ROOT = Path(__file__).resolve().parent.parent
PACK_JSON = ("manifest.json", "content.json")


class RunError(Exception):
    pass


def json_text(value):
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def write_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(json_text(value))
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_json(path):
    return strict_json(path.read_text(encoding="utf-8-sig"))


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class Run:
    def __init__(self, output, provider, retries, module):
        output.mkdir(parents=True, exist_ok=True)
        self.path = Path(tempfile.mkdtemp(prefix="run-", dir=output))
        (self.path / "calls").mkdir()
        self.provider = provider
        self.module = module
        self.retries = retries
        self.call_number = 0

    def trace(self, event, **fields):
        with (self.path / "trace.jsonl").open("a", encoding="utf-8") as stream:
            entry = {"time": datetime.now(timezone.utc).isoformat(), "event": event, **fields}
            stream.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def ask(self, stage, context, check, skill_names=()):
        prompt_name = self.module.PROMPTS.get(stage, stage)
        prompt = (ROOT / "prompts" / f"{prompt_name}.md").read_text(encoding="utf-8")
        repair = (ROOT / "prompts" / "repair.md").read_text(encoding="utf-8")
        skills = {
            name: (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            for name in skill_names
        }
        sections = [prompt, *skills.values()]
        if stage in ("intent", "plan", "project-plan"):
            sections.insert(1, (ROOT / "context" / "stardew-valley.md").read_text(encoding="utf-8"))
        system = "\n\n".join(sections)
        correction = {}
        for attempt in range(1, self.retries + 2):
            self.call_number += 1
            detail = self.path / "calls" / f"{self.call_number:03d}.json"
            messages = {**context, **correction}
            call = {
                "stage": stage,
                "module": self.module.KEY,
                "attempt": attempt,
                "model": self.provider.model,
                "skills": list(skills),
                "system": system if attempt == 1 else system + "\n\n" + repair,
                "input": messages,
            }
            self.trace("model_call", stage=stage, attempt=attempt, record=detail.name)
            write_json(detail, call)
            try:
                text = self.provider.complete(call["system"], messages)
            except ProviderError as error:
                write_json(detail, {**call, "provider_error": str(error)})
                raise
            try:
                result = model_json(text)
                issues = check(result)
            except ValueError as error:
                result = None
                issues = [str(error)]
            write_json(detail, {**call, "output": text, "issues": issues})
            self.trace("checked", stage=stage, attempt=attempt, issues=issues)
            if not issues:
                return result
            correction = {"previous_output": result if result is not None else text, "issues": issues}
        raise RunError(f"{stage} 阶段检查失败。{' '.join(issues)}")


def check_icon_spec(spec):
    render_icon(spec)
    return []


def save_pack(run, candidate, pack, assets, extra):
    pack_dir = run.path / "pack" / f"[CP] {pack['mod_id']}"
    pack_dir.mkdir(parents=True)
    if not hasattr(run.module, "compile"):
        candidate["content"]["Changes"].sort(key=lambda patch: (patch["Target"], patch.get("TargetField", [])))
    files = {
        "manifest.json": json_text(candidate["manifest"]).encode("utf-8"),
        "content.json": json_text(candidate["content"]).encode("utf-8"),
        **assets,
    }
    for name, data in files.items():
        destination = pack_dir / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
    for name, data in extra.items():
        destination = pack_dir.parent / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
    archive = run.path / f"{pack['mod_id']}-{pack['version']}.zip"
    with ZipFile(archive, "x", compression=ZIP_DEFLATED) as zip_file:
        for name in files:
            zip_file.write(pack_dir / name, f"{pack_dir.name}/{name}")
        for name in extra:
            zip_file.write(pack_dir.parent / name, name)
    return {
        "pack_dir": pack_dir.relative_to(run.path).as_posix(),
        "zip": archive.name,
        "zip_sha256": sha256(archive.read_bytes()),
        "pack_sha256": {name: sha256(data) for name, data in files.items()},
        **({"companion_sha256": {name: sha256(data) for name, data in extra.items()}} if extra else {}),
    }


def verified_pack(directory, report):
    if report.get("status") != "built":
        raise RunError("来源运行没有通过静态检查。")
    pack = report["identity"]
    module = report_module(report)
    if not valid_mod_id(pack["mod_id"]) or pack["icon"] != module.ICON:
        raise RunError("来源运行的模组标识无效。")
    plan = report[module.PLAN_KEY]
    if check_plan(module, {"status": "ready", module.PLAN_KEY: plan}):
        raise RunError("来源运行的模组方案无效。")
    path = directory / "pack" / f"[CP] {pack['mod_id']}"
    for name in (*PACK_JSON, *asset_files(report, module)):
        if sha256((path / name).read_bytes()) != report["pack_sha256"][name]:
            raise RunError(f"{name} 与构建记录不一致。请使用原始产物。")
    for name in companion_paths(report, module):
        if sha256((path.parent / name).read_bytes()) != report["companion_sha256"][name]:
            raise RunError(f"{name} 与附属包构建记录不一致。")
    return path


def asset_files(report, module, *, include_generated=True):
    plan, pack = report[module.PLAN_KEY], report["identity"]
    files = {spec["icon"]: key for key, spec in module.asset_specs(plan, pack).items()}
    if include_generated and hasattr(module, "generated"):
        files.update(dict.fromkeys(module.generated(plan, pack)))
    return files


def companion_paths(report, module):
    if hasattr(module, "sibling"):
        plan, pack = report[module.PLAN_KEY], report["identity"]
        return module.sibling(plan, pack).keys()
    return ()


def prepare_assets(run, request, specs, image_mode, source_images, plan_key, image_description=None):
    if None in source_images and None not in specs and len(specs) == 1:
        source_images = {next(iter(specs)): source_images[None]}
    assets, sources = {}, {}
    for key, spec in specs.items():
        filename = spec["icon"]
        if key in source_images:
            data = source_images[key]
            source = "reused" if image_mode == "reused" else "uploaded"
        elif image_mode == "ai":
            context = {"request": request, plan_key: spec["subject"]}
            if image_description is not None:
                context["image_description"] = image_description
            if key is not None:
                context["entry"] = key
            data = render_icon(run.ask("icon", context, check_icon_spec, ("pixel-icon",)))
            source = "ai"
        else:
            data = placeholder()
            source = "placeholder"
        if getattr(run.module, "ASSETS", {}):
            run.module.ASSETS[key].validate(data)
        else:
            run.module.validate_asset(data)
        assets[filename], sources[filename] = data, source
    return assets, sources


def build(run, request, settings, image_mode, source_images, previous=None, allowed=(), entry=None, requirements=(), image_description=None):
    module = run.module
    key = module.PLAN_KEY
    report = {
        "status": "running", "module": module.KEY, "identity": settings, "model": run.provider.model,
        "icon_source": image_mode,
        "checks": {"static": "pending", "game_data": "pending", module.MANUAL_CHECK: "pending"},
    }
    report_path = run.path / "report.json"
    if previous:
        report["previous_run"] = str(previous["path"])
        report["allowed_fields"] = list(allowed)
    if entry is not None:
        report["entry"] = entry
    if requirements:
        report["price_requirements"] = requirements
    write_json(report_path, report)
    (run.path / "request.txt").write_text(request + "\n", encoding="utf-8")
    try:
        plan_context = {"request": request, "identity": settings, "icon_source": image_mode, **module.PLAN_CONTEXT}
        if image_description is not None:
            write_json(run.path / "image-description.json", image_description)
            plan_context["image_description"] = image_description
            report["image_description"] = "image-description.json"
        if requirements:
            plan_context["price_requirements"] = requirements
        if source_images:
            plan_context["image_keys"] = [key for key in source_images if key is not None]
        prior_plan = previous["plan"] if previous else None
        if previous:
            plan_context.update({f"previous_{key}": prior_plan, "allowed_fields": list(allowed)})
        if entry is not None:
            plan_context["entry"] = entry

        catalog = describe_skills(ROOT / "skills", module.SKILL_CANDIDATES)
        intent_context = {**plan_context, "module": module.KEY, "skill_catalog": catalog}
        intent = run.ask("intent", intent_context, lambda result: check_intent(result, request, module, entry, catalog))
        write_json(run.path / "intent.json", intent)
        matches = intent["skill_matches"]
        plan_skills = list(dict.fromkeys((*module.CORE_SKILLS, *(match["id"] for match in matches))))
        report["skills"] = {"matched": matches, "plan": plan_skills}
        plan_context["intent"] = intent
        if module is item:
            requirements = merge_price_requirements(requirements, intent["prices"], entry)
            if requirements:
                report["price_requirements"] = requirements
                plan_context["price_requirements"] = requirements

        def check_specification(result):
            issues = check_plan(module, result, prior_plan, allowed, entry, requirements)
            if issues or result["status"] != "ready" or not source_images:
                return issues
            specs = module.asset_specs(result[key], settings)
            extra = source_images.keys() - specs.keys()
            if None in extra:
                return [] if len(specs) == 1 else ["上传了一张未指定物品键的图标。请保留单件方案，或用 --item-icon 指定每件物品。"]
            return [f"方案没有关联这些图标的物品键 {'、'.join(sorted(extra))}。"] if extra else []

        plan = run.ask("plan", plan_context, check_specification, plan_skills)
        write_json(run.path / "plan.json", plan)
        if plan["status"] != "ready":
            report.update(status=plan["status"], message=plan["reason"])
            return report
        specification = plan[key]
        specs = module.asset_specs(specification, settings)
        assets, sources = prepare_assets(run, request, specs, image_mode, source_images, key, image_description)
        report["asset_sources"] = sources
        extra = {}
        if hasattr(module, "compile"):
            issues = module.validate_assets(specification, assets)
            if issues:
                raise RunError(" ".join(issues))
            candidate = module.compile(specification, settings)
            for filename, values in module.generated(specification, settings).items():
                assets[filename] = json_text(values).encode("utf-8")
                sources[filename] = "generated"
            for filename, values in module.sibling(specification, settings).items():
                extra[filename] = assets[values] if isinstance(values, str) else json_text(values).encode("utf-8")
            report["skills"]["author"] = []
            report["author_mode"] = "compiled"
            issues = check_candidate(module, candidate, specification, settings)
            run.trace("checked", stage="compile", issues=issues)
            if issues:
                raise RunError(" ".join(issues))
        else:
            context = {"identity": settings, key: specification, **module.PLAN_CONTEXT}
            if specs and None not in specs:
                context["item_assets"] = {name: {key: value for key, value in spec.items() if key != "subject"} for name, spec in specs.items()}
            if previous:
                context.update(previous_pack=previous["candidate"], allowed_fields=list(allowed))
            author_skills = ["content-patcher", *plan_skills]
            if module is item and "stardew-shops" not in author_skills:
                if any(obj["shop_id"] is not None for obj in item.entries(specification).values()):
                    author_skills.append("stardew-shops")
            report["skills"]["author"] = author_skills
            candidate = run.ask("author", context, lambda result: check_candidate(module, result, specification, settings), author_skills)
        report.update(save_pack(run, candidate, settings, assets, extra))
        if previous:
            changes = []
            for document in ("manifest", "content"):
                name = document + ".json"
                changes.extend(difflib.unified_diff(
                    json_text(previous["candidate"][document]).splitlines(keepends=True),
                    json_text(candidate[document]).splitlines(keepends=True),
                    fromfile=f"old/{name}", tofile=f"new/{name}",
                ))
            (run.path / "changes.diff").write_text("".join(changes), encoding="utf-8")
        report["checks"]["static"] = "passed"
        report.update({"status": "built", key: specification})
        return report
    except (RunError, ProviderError, ValueError, OSError) as error:
        report.update(status="failed", message=str(error))
        return report
    finally:
        report["model_calls"] = run.call_number
        write_json(report_path, report)
        run.trace("finished", status=report["status"])
