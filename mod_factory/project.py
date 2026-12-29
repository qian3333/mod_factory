"""单写者项目状态、独立任务执行和组合包发布。"""
import json
import os
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import project_versions
from .content import FORMAT, expected_manifest, valid_mod_id
from .guidance import for_task
from .gameplay_conditions import Target
from .modules import MODULES, item
from .modules.defined import Asset
from .modules.runtime_content import merge_ftm_bundle
from .project_plan import checked_assignments, contract
from .provider import supports_fast_retry
from .relations import identity_issues, resolved_links
from .release_checks import verify_archive
from .runner import RunError, checked_zip_digest, json_text, read_json, replace_file, sha256, write_json
from .setting_sources import build_report, format_report


class ProjectBusy(RunError):
    pass


@contextmanager
def project_lock(root, filename=".lock", *, busy_message="已有进程正在修改项目。可以用 project status 查看进度。"):
    with (root / filename).open("a+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ProjectBusy(busy_message) from None
        yield


def import_assets(root, state, assignments):
    changed = set()
    for raw in assignments:
        alias, sep, filename = raw.partition("=")
        if not sep or not filename or not item.valid_key(alias):
            raise ValueError("请按 别名=本地文件 提供素材。别名使用小写英文字母、数字和下划线。")
        data = Path(filename).read_bytes()
        digest = sha256(data)
        assets_dir = root / "assets"
        assets_dir.mkdir(exist_ok=True)
        path = assets_dir / digest
        if not path.exists() or sha256(path.read_bytes()) != digest:
            with tempfile.NamedTemporaryFile(dir=assets_dir, delete=False) as stream:
                stream.write(data)
            temporary = Path(stream.name)
            try:
                replace_file(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
        if state["assets"].get(alias) != digest:
            state["assets"][alias] = digest
            changed.add(alias)
    return changed


def run_worker(job, seconds):
    from .workbench_limits import account_scope
    env = None
    if scope := account_scope.get():
        job = {**job, "account_scope": scope}
        env = {k: v for k, v in os.environ.items() if not k.startswith("MOD_FACTORY_")}
        env["MOD_FACTORY_KNOWLEDGE"] = "skills-only"
    elif "task" in job:
        env = {k: v for k, v in os.environ.items() if k.upper() != "MOD_FACTORY_API_KEY"}
    try:
        result = subprocess.run([sys.executable, "-m", "mod_factory.project_worker"],
                                input=json_text(job).encode("utf-8"), capture_output=True, timeout=seconds, env=env)
    except subprocess.TimeoutExpired:
        return {"status": "interrupted", "kind": "deadline", "message": f"任务超过 {seconds} 秒。"}
    if result.returncode:
        return {"status": "interrupted", "kind": "exit", "message": f"工作进程退出码 {result.returncode}。"}
    try:
        return json.loads(result.stdout)
    except ValueError:
        return {"status": "interrupted", "kind": "exit", "message": "工作进程未提交执行结果。"}


def attempt(root, state, key, record, provider, seconds, node=None, guidance=None, *, checkpoint, pause_signal=None):
    history = record.setdefault("attempts", [])
    sequence = len(history) + 1
    directory = root / "attempts" / key / str(sequence)
    while directory.exists():
        sequence += 1
        directory = directory.with_name(str(sequence))
    for field in ("kind", "digest", "retry_at"):
        record.pop(field, None)
    record.update(status="running", message="")
    stage = "plan" if node is None else ("author" if provider is not None else "compile")
    state["status"] = "planning" if node is None else "running"
    history.append({"directory": directory.relative_to(root).as_posix(), "status": "running",
                    "revision": state["revision"], "stage": stage})
    write_json(checkpoint, state)
    directory.mkdir(parents=True)
    job = {k: state[k] for k in ("request", "assets", "mod_id", "retries")}
    job.update(root=str(root), directory=str(directory), provider=provider)
    if pause_signal is not None and provider is not None:
        job["pause_token"] = pause_signal.token
    if node is not None:
        source = state.get("wiki", {})
        job.update(task=node.key, plan=state["plan"], guidance_mode=source.get("replay_mode", source.get("mode", "saved_plan")))
        if guidance is not None:
            job["guidance"] = for_task(guidance, node.module.KEY, node.goals, node.goal_ids, node.key)
    else:
        job["answers"] = state.get("answers", [])
        job["revision"] = state["revision"]
    result = run_worker(job, seconds)
    if result.get("requests"):
        history[-1]["requests"] = result.pop("requests")
    if node is None:
        conditions_path = directory / "conditions.json"
        state.pop("gameplay_conditions", None)
        if conditions_path.is_file():
            conditions = read_json(conditions_path)
            state["gameplay_conditions"] = {"record": conditions_path.relative_to(root).as_posix(),
                                            "status": conditions["status"], "unverified": conditions["unverified"]}
            history[-1]["gameplay_conditions"] = state["gameplay_conditions"]
    if result["status"] == "succeeded":
        if node is None:
            write_json(directory / "proposal.json", result["plan"])
            guidance = read_json(directory / "wiki.json")
            write_json(root / "wiki.json", guidance)
            state["wiki"] = {"record": "wiki.json", "mode": "model", "lookup_status": guidance["lookup_status"],
                            "sha256": sha256((directory / "wiki.json").read_bytes()),
                            "attempt_record": (directory / "wiki.json").relative_to(root).as_posix()}
        else:
            history[-1]["digest"] = result["digest"]
            try:
                checked_fragment(root, node, record, state["assets"])
            except (ValueError, KeyError, FileNotFoundError) as error:
                result = {"status": "failed", "kind": "integrity", "message": str(error)}
    history[-1].update({k: v for k, v in result.items() if k != "plan"})
    record.update({k: v for k, v in result.items() if k != "plan"})
    if result.get("kind") in ("temporary", "configuration", "budget"):
        state["service_error"] = {k: result[k] for k in ("kind", "message", "retry_at") if k in result}
    if result.get("kind") == "storage":
        state["status"] = "storage_error"
    write_json(checkpoint, state)
    if result.get("kind") == "storage":
        raise RunError(result["message"])
    return result


def checked_fragment(root, node, record, assets):
    last = record["attempts"][-1]
    directory = root / last["directory"]
    data = (directory / "fragment.json").read_bytes()
    if sha256(data) != last.get("digest"):
        raise ValueError(f"{node.key} 的任务结果哈希不符。")
    fragment = json.loads(data)
    errors = node.module.check_patches(fragment["changes"], node.spec, node.pack)
    if errors:
        raise ValueError(f"{node.key} 的产物与分工不符。{' '.join(errors)}")
    main = f"[CP] {node.pack['mod_id']}/"
    sources = {name: assets[node.bindings[slot]] for slot, name in node.asset_paths().items()}
    sources.update({name: sha256(json_text(value).encode("utf-8")) for name, value in node.generated().items()})
    expected = {main + name: digest for name, digest in sources.items()}
    for name, value in node.companions().items():
        expected[name] = sources[value] if isinstance(value, str) else sha256(json_text(value).encode("utf-8"))
    if fragment["files"] != expected:
        raise ValueError(f"{node.key} 的文件或内容哈希与分工不符。")
    files = {}
    for name, digest in fragment["files"].items():
        source = directory / "files" / name
        if sha256(source.read_bytes()) != digest:
            raise ValueError(f"{node.key} 的文件 {name} 哈希不符。")
        files[name] = source
    return fragment["changes"], files


def publish(root, state, nodes):
    main = f"[CP] {state['mod_id']}/"
    files, changes, dependencies = {}, [], {}
    ftm, hashes, regions = {}, {}, {}
    for node in nodes:
        patches, paths = checked_fragment(root, node, state["tasks"][node.key], state["assets"])
        for slot, path in node.asset_paths().items():
            hashes[main + path] = state["assets"][node.bindings[slot]]
        if node.module.KEY in ("enemy", "dungeon"):
            bundle = {name: read_json(paths.pop(name)) for name in node.companions()}
            merge_ftm_bundle(ftm, bundle, state["mod_id"])
        for name, path in paths.items():
            if name in files:
                raise ValueError(f"组包时发现重复文件 {name}。")
            files[name] = path
        regions[node.key] = len(changes), len(changes) + len(patches), tuple(node.generated())
        changes.extend(patches)
        for dep in node.pack.get("dependencies", ()):
            name, version = dep["UniqueID"], tuple(map(int, dep["MinimumVersion"].split(".")))
            dependencies[name] = max(dependencies.get(name, ()), version)
    if ftm.keys() & files.keys():
        raise ValueError("其他任务试图覆盖已合并的 FTM 文件。")
    identity = {**nodes[0].pack, "dependencies": [
        {"UniqueID": name, "MinimumVersion": ".".join(map(str, version)), "IsRequired": True}
        for name, version in sorted(dependencies.items())]}
    manifest = expected_manifest({"name": state["mod_id"], "description": nodes[0].spec["description"]}, identity)
    release = root / "releases"
    release.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=release, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr(ZipInfo(main + "manifest.json"), json_text(manifest), ZIP_DEFLATED)
            archive.writestr(ZipInfo(main + "content.json"), json_text({"Format": FORMAT, "Changes": changes}), ZIP_DEFLATED)
            for name in sorted(files.keys() | ftm.keys()):
                data = json_text(ftm[name]).encode("utf-8") if name in ftm else files[name].read_bytes()
                archive.writestr(ZipInfo(name), data, ZIP_DEFLATED)
        digest = checked_zip_digest(temporary)
        tasks = [(n.key, n.module.KEY, n.spec, n.pack, n.asset_paths()) for n in nodes]
        audit = verify_archive(temporary, state["mod_id"], tasks, hashes,
                               links=state["requirements"]["links"], regions=regions)
        path = release / f"{state['mod_id']}-r{state['revision']}-{digest[:12]}.zip"
        if not path.exists() or sha256(path.read_bytes()) != digest:
            replace_file(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return {"zip": path.relative_to(root).as_posix(), "sha256": digest, "archive_audit": audit, "created": time.time(),
            "checks": {"static": "passed", "game": "pending"}}


def setting_status(root, state):
    record = state.get("setting_sources")
    if not record:
        if state.get("plan") is None:
            return {"status": "awaiting_plan", "reason": "项目尚未接受分工方案。"}
        return {"status": "not_recorded", "reason": "该项目接受方案时未记录设定来源。"}
    try:
        data = (root / record["record"]).read_bytes()
        if sha256(data) == record["sha256"]:
            return {**json.loads(data), **record}
    except (OSError, ValueError):
        pass
    return {**record, "status": "unavailable", "reason": "设定来源文件缺失或内容有变。"}


def summary(root, state):
    return {**{k: state[k] for k in ("status", "mod_id", "revision", "planner", "tasks", "release")},
            "setting_sources": setting_status(root, state),
            "versions": project_versions.listing(state),
            "requirements": state.get("requirements"),
            **({"wiki": state["wiki"]} if "wiki" in state else {}),
            **({"gameplay_conditions": state["gameplay_conditions"]} if "gameplay_conditions" in state else {}),
            **({"groups": state["plan"]["groups"]} if (state.get("plan") or {}).get("groups") else {}),
            "service_error": state.get("service_error"), "publish_error": state.get("publish_error"),
            "uncovered": (state.get("plan") or {}).get("uncovered", [])}


def interrupted(record):
    if record.get("status") == "running":
        record.update(status="interrupted", message="上次进程在提交结果前退出。")
        record["attempts"][-1].update(status="interrupted", kind="exit")


def approval_digest(state):
    # 绑定已核对的原话和方案。补图和重试不得替换它们。
    payload = {k: state[k] for k in ("mod_id", "request", "plan")}
    return sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8"))


def check_bound_assets(root, state):
    """按规划后的用途检查已有文件。缺件留给上传或补图步骤。"""
    errors = {}
    for task in state["tasks"].values():
        specs = contract(MODULES[task["module"]])["assets"]
        for slot, alias in task["assets"].items():
            if alias not in state["assets"] or alias in errors:
                continue
            spec = specs[slot]
            digest = state["assets"][alias]
            try:
                if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                    raise ValueError("素材摘要无效。")
                data = (root / "assets" / digest).read_bytes()
                if sha256(data) != digest:
                    raise ValueError("文件已变更。")
                Asset(spec["file"], spec["width"], spec["height"]).validate(data)
            except OSError:
                errors[alias] = "无法读取文件。请重新上传素材。"
            except ValueError as error:
                errors[alias] = str(error)
    if errors:
        state["binding_errors"] = errors
    else:
        state.pop("binding_errors", None)


def execute(root, state, args, provider_factory, *, checkpoint=None):
    path = checkpoint or root / "project.json"
    provider = None
    pause_signal = getattr(args, "pause_signal", None)

    def model():
        nonlocal provider
        if provider is None:
            configured = provider_factory(args)
            provider = dict(base_url=configured.url, model=configured.model, api_key=configured.api_key,
                            timeout=configured.timeout)
            if getattr(configured, "usage_root", None):
                provider["usage_root"] = str(configured.usage_root)
            if getattr(configured, "disable_thinking", False):
                provider["disable_thinking"] = True
        return provider

    planner = state["planner"]
    retry = set(getattr(args, "retry", []))
    unknown = retry - state["tasks"].keys() - {"@plan", "@service"}
    if unknown:
        raise ValueError(f"未知重试任务 {sorted(unknown)}。")
    interrupted(planner)
    for record in state["tasks"].values():
        interrupted(record)
    service = state.get("service_error")
    if service and "@service" in retry:
        if service.get("retry_at", 0) > time.time():
            raise ValueError("模型服务仍在退避期。请在 retry_at 指定时间后恢复。")
        if getattr(args, "fast_retry", False):
            current = model()
            if not supports_fast_retry(current["base_url"], current["model"]):
                raise ValueError("模型设置已变化。请使用普通恢复。")
        state.pop("service_error")
        if planner.get("kind") in ("configuration", "temporary", "budget"):
            retry.add("@plan")
        retry.update(k for k, r in state["tasks"].items() if r.get("kind") in ("configuration", "temporary", "budget"))
    revised = getattr(args, "revised_request", None)
    if "@plan" in retry and (state["plan"] is not None or revised):
        if service:
            raise ValueError("请先用 @service 恢复模型服务。")
        if state["release"] or retry != {"@plan"}:
            raise ValueError("只能对尚未发布的项目单独执行 @plan。")
        # 保留旧分工、任务记录和尝试目录。后续重用任务名时也不能覆盖旧结果。
        snapshot = root / "history" / f"project-r{state['revision']}.json"
        snapshot.parent.mkdir(exist_ok=True)
        write_json(snapshot, state)
        if revised and revised != state["request"]:
            state.update(request=revised, original_request=revised, answers=[])
        state.pop("confirmed_plan", None)
        if getattr(args, "review_plan", False):
            state["review_plan"] = True
        for field in ("requirements", "wiki", "setting_sources", "gameplay_conditions", "publish_error", "binding_errors"):
            state.pop(field, None)
        planner.update(status="pending", message="")
        state.update(revision=state["revision"] + 1, plan=None, tasks={}, status="pending")
        write_json(path, state)
    if state["plan"] is None:
        supplied = getattr(args, "plan", None)
        if supplied:
            try:
                proposal = read_json(supplied)
            except (ValueError, OSError) as error:
                planner.update(status="failed", kind="preflight", message=str(error))
                state["status"] = "failed"
                write_json(path, state)
                return
            write_json(root / "wiki.json", {"request": state["request"], "mode": "supplied_plan", "goals": []})
            state["wiki"] = {"record": "wiki.json", "mode": "supplied_plan"}
            state["gameplay_conditions"] = {"status": "not_evaluated", "reason": "直接采用了传入的方案。"}
        elif planner["status"] == "succeeded" and planner.get("attempts"):
            proposal = read_json(root / planner["attempts"][-1]["directory"] / "proposal.json")
        elif state.get("service_error") or (planner["status"] in ("failed", "interrupted", "waiting_input")
                                          and "@plan" not in retry):
            state["status"] = planner["status"]
            write_json(path, state)
            return
        else:
            try:
                config = model()
            except (RunError, ValueError) as error:
                state["service_error"] = {"kind": "configuration", "message": str(error)}
                planner.update(status="failed", **state["service_error"])
                state["status"] = "failed"
                write_json(path, state)
                return
            if "@service" in retry and getattr(args, "fast_retry", False):
                config = {**config, "fast_retry": True}
            result = attempt(root, state, "planner", planner, config, args.task_timeout, checkpoint=path,
                             pause_signal=pause_signal)
            if result["status"] != "succeeded":
                state["status"] = result["status"]
                write_json(path, state)
                return
            proposal = result["plan"]
        if (isinstance(proposal, dict) and set(proposal) == {"question"}
                and isinstance(proposal["question"], str) and 0 < len(proposal["question"].strip()) <= 500):
            planner.update(status="waiting_input", message=proposal["question"])
            state["status"] = "waiting_input"
            write_json(path, state)
            return
        try:
            nodes = checked_assignments(proposal, state["request"], state["mod_id"])
            conflicts = identity_issues(nodes)
            if conflicts:
                raise ValueError(" ".join(conflicts))
            links = resolved_links(proposal["tasks"], nodes)
        except (ValueError, KeyError, TypeError) as error:
            planner.update(status="failed", kind="preflight", message=str(error))
            state["status"] = "failed"
            write_json(path, state)
            return
        state["plan"] = proposal
        state["requirements"] = {"sha256": approval_digest(state), "links": links,
                                 "relations": read_json(root / "wiki.json").get("relations", [])}
        if supplied:
            sources_path = root / "setting-sources.json"
            targets = [Target(n.key, n.module.KEY, n.spec, set(), game_id=n.pack.get("entry_id")) for n in nodes]
            sources, _ = build_report(targets, mode="supplied")
            write_json(sources_path, sources)
        else:
            sources_path = root / planner["attempts"][-1]["directory"] / "setting-sources.json"
        if sources_path.is_file():
            state["setting_sources"] = {"record": sources_path.relative_to(root).as_posix(),
                                        "sha256": sha256(sources_path.read_bytes())}
        state["tasks"] = {n.key: {"status": "pending", "attempts": [], "module": n.module.KEY,
                                  "goals": n.goals, **({"goal_ids": list(n.goal_ids)} if n.goal_ids else {}),
                                  "depends_on": list(n.depends), "assets": n.bindings,
                                  "writes": [list(claim) for claim in n.claims()]} for n in nodes}
        planner.update(status="succeeded", message="")
        write_json(path, state)
    elif getattr(args, "plan", None):
        raise ValueError("该项目已有确定的分工。请新建项目使用另一份方案。")
    else:
        try:
            approved = state.get("requirements")
            if approved and approved["sha256"] != approval_digest(state):
                raise ValueError("需求或分工与已接受的方案不符。请恢复原项目或重新规划。")
            nodes = checked_assignments(state["plan"], state["request"], state["mod_id"])
            conflicts = identity_issues(nodes)
            if conflicts:
                raise ValueError(" ".join(conflicts))
            if approved is None:
                state["requirements"] = {"sha256": approval_digest(state), "relations": [], "legacy": True}
            links = resolved_links(state["plan"]["tasks"], nodes)
            if state["requirements"].setdefault("links", links) != links:
                raise ValueError("对象引用与接受方案时的游戏 ID 不符。请重新规划。")
        except (ValueError, KeyError, TypeError) as error:
            state.update(status="publish_failed", release=None, publish_error=str(error))
            write_json(path, state)
            return

    # 工作台在校验分工后暂停。CLI 恢复同一个项目也不能跳过确认。
    if state.get("review_plan") and state.get("confirmed_plan") != approval_digest(state):
        check_bound_assets(root, state)
        if (state["review_plan"] == "complex" and len(nodes) <= 2 and not state["plan"]["uncovered"]
                and not state.get("binding_errors")):
            state["confirmed_plan"] = approval_digest(state)
        else:
            state["status"] = "awaiting_confirmation"
            write_json(path, state)
            return

    def pause_requested():
        if getattr(args, "pause_requested", lambda: False)():
            state["status"] = "paused"
            write_json(path, state)
            return True
        return False

    guidance = None
    wiki_record = state.get("wiki", {})
    if wiki_record.get("mode") == "model":
        for filename in (wiki_record["attempt_record"], wiki_record["record"]):
            try:
                data = (root / filename).read_bytes()
            except OSError:
                continue
            if sha256(data) == wiki_record["sha256"]:
                guidance = json.loads(data)
                break
        wiki_record["replay_mode"] = "model" if guidance is not None else "review_unavailable"
    state["status"] = "running"
    for node in nodes:
        if pause_requested():
            return
        record = state["tasks"][node.key]
        blocked = [d for d in node.depends if state["tasks"][d]["status"] != "succeeded"]
        if blocked:
            causes = {cause for dep in blocked for cause in state["tasks"][dep].get("root_causes", [dep])}
            if record["status"] != "blocked":
                record["before_blocked"] = record["status"]
            record.update(status="blocked", message="等待上游 " + ", ".join(blocked),
                          blocked_by=blocked, root_causes=sorted(causes))
            continue
        if "blocked_by" in record:
            record["status"] = record.pop("before_blocked", "pending")
            record.pop("blocked_by")
            record.pop("root_causes", None)
            record["message"] = record["attempts"][-1].get("message", "") if record["attempts"] else ""
        if record["status"] == "succeeded":
            try:
                checked_fragment(root, node, record, state["assets"])
                continue
            except (ValueError, FileNotFoundError) as error:
                if checkpoint is not None:
                    raise RunError(f"无法复用任务 {node.key}。请先检查原版本的任务结果。") from error
                record.update(status="failed", kind="integrity", message=str(error))
                state["release"] = None
        if record["status"] in ("failed", "interrupted", "waiting_input") and node.key not in retry:
            continue
        missing = {slot: alias for slot, alias in node.bindings.items() if alias not in state["assets"]}
        if missing:
            assets = contract(node.module)["assets"]
            details = []
            for slot, alias in missing.items():
                spec = assets[slot]
                size = f"{spec['width']}×{spec['height']} " if spec["width"] and spec["height"] else ""
                extension = Path(spec["file"]).suffix[1:].upper()
                details.append(f"{alias}（{slot}，{size}{extension}）")
            record.update(status="waiting_input", message="请补交素材 " + "、".join(details))
            continue
        config = None
        if getattr(args, "model_author", False) and node.module.KEY in ("item", "recipe", "skin"):
            if state.get("service_error"):
                record.update(status="blocked", message="等待模型服务恢复。")
                continue
            try:
                config = model()
            except (RunError, ValueError) as error:
                state["service_error"] = {"kind": "configuration", "message": str(error)}
                record.update(status="blocked", message=str(error))
                continue
        attempt(root, state, "task-" + node.key, record, config, args.task_timeout, node, guidance, checkpoint=path)
    if pause_requested():
        return
    complete = all(r["status"] == "succeeded" for r in state["tasks"].values()) and not state["plan"]["uncovered"]
    if complete and nodes:
        current = state["release"]
        if (not current or not current.get("archive_audit") or not (root / current["zip"]).is_file()
                or sha256((root / current["zip"]).read_bytes()) != current["sha256"]):
            try:
                state["release"] = publish(root, state, nodes)
            except (ValueError, OSError) as error:
                state.update(status="publish_failed", release=None, publish_error=str(error))
                write_json(path, state)
                return
        state.pop("publish_error", None)
        state["status"] = "built"
    else:
        state["status"] = "incomplete"
        state["release"] = None
    write_json(path, state)


def create_project(root, request, mod_id, retries, assets, *, original_request=None, answers=()):
    mod_id = mod_id or "Local.Project" + os.urandom(5).hex()
    if not valid_mod_id(mod_id):
        raise ValueError("模组 ID 须使用作者.项目格式。")
    root.mkdir(parents=True, exist_ok=False)
    with project_lock(root):
        state = {"schema": 1, "revision": 1, "status": "pending", "mod_id": mod_id, "request": request,
                 "original_request": original_request or request, "assets": {}, "retries": retries, "plan": None,
                 "planner": {"status": "pending"}, "tasks": {}, "release": None}
        if answers:
            state["answers"] = list(answers)
        write_json(root / "project.json", state)
        import_assets(root, state, assets)
        write_json(root / "project.json", state)


def attach_assets(root, state, assignments, *, sources=None):
    original_assets = state["assets"].copy()
    changed = import_assets(root, state, assignments)
    if changed:
        nodes = checked_assignments(state["plan"], state["request"], state["mod_id"]) if state["plan"] else []
        affected = set()
        for node in nodes:
            if changed.intersection(node.bindings.values()) or affected.intersection(node.depends):
                if not affected and state["release"]:
                    previous = {**state, "assets": original_assets}
                    state["versions"] = project_versions.archive(root, previous, sources)
                affected.add(node.key)
                record = state["tasks"][node.key]
                for field in ("before_blocked", "blocked_by", "root_causes"):
                    record.pop(field, None)
                record.update(status="pending", message="素材已更新。")
        if affected or not nodes:
            if state["release"]:
                state["change"] = {"note": "替换素材 " + "、".join(sorted(changed)), "affected": sorted(affected)}
            state.update(revision=state["revision"] + 1, status="pending", release=None)
    if state.get("review_plan") and state["plan"] and state.get("confirmed_plan") != approval_digest(state):
        check_bound_assets(root, state)
        state["status"] = "awaiting_confirmation"
    write_json(root / "project.json", state)


def answer_question(root, state, text):
    if state["plan"] is not None or state["planner"]["status"] != "waiting_input":
        raise ValueError("当前项目没有待回答的规划问题。")
    answer = text.strip()
    if not answer or len(answer) > 6000:
        raise ValueError("回答须为 1 至 6000 字。")
    state.setdefault("answers", []).append({"question": state["planner"]["message"], "answer": answer})
    state["request"] += "\n" + answer
    state["planner"].update(status="pending", message="")
    state.pop("gameplay_conditions", None)
    state.update(revision=state["revision"] + 1, status="pending")
    write_json(root / "project.json", state)


def update_project(root, args, provider_factory):
    path = root / "project.json"
    with project_lock(root):
        state = read_json(path)
        if args.operation == "asset":
            attach_assets(root, state, args.asset)
        elif args.operation == "answer":
            answer_question(root, state, args.text)
        else:
            execute(root, state, args, provider_factory)
        return state


def project_command(args, provider_factory, request_reader):
    root = args.project.resolve()
    if args.operation == "status":
        state = read_json(root / "project.json")
        print(format_report(setting_status(root, state)) if args.settings else json_text(summary(root, state)))
        return 0
    if args.operation == "new":
        create_project(root, request_reader(args), args.mod_id, args.retries, args.asset)
    state = update_project(root, args, provider_factory)
    print(json_text(summary(root, state)))
    return int(args.operation in ("new", "resume") and state["status"] != "built")
