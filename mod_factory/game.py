import os
import re
import shutil
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, BadZipFile

from .content import FORMAT
from .modules import MODULES, report_module
from .runner import PACK_JSON, asset_files, companion_paths, read_json, RunError, sha256, verified_pack, write_json


def exports_for_run(module, report):
    if hasattr(module, "export_targets"):
        return module.export_targets(report[module.PLAN_KEY], report["identity"])
    return module.EXPORTS


def prepare_session(run_dir, game_dir, patcher_dir, dependency_dirs, required_mods):
    if run_dir.is_relative_to(patcher_dir.resolve()):
        raise RunError("Content Patcher 目录不得包含运行目录。")
    exe = game_dir / "StardewModdingAPI.exe"
    if not exe.is_file():
        raise RunError("游戏目录缺少 StardewModdingAPI.exe。请先安装 Windows 版 SMAPI。")
    patcher = read_json(patcher_dir / "manifest.json")
    if not isinstance(patcher, dict) or patcher.get("UniqueID") != "Pathoschild.ContentPatcher" or not (patcher_dir / "ContentPatcher.dll").is_file():
        raise RunError("指定目录不是可用的 Content Patcher 安装目录。")
    version = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", patcher.get("Version", ""))
    minimum = tuple(int(part) for part in FORMAT.split("."))
    if not version or tuple(map(int, version.groups())) < minimum:
        raise RunError(f"测试需要 Content Patcher {FORMAT} 或更高的正式版本。")
    dependencies = {}
    for directory in dependency_dirs:
        directory = directory.resolve()
        if run_dir.is_relative_to(directory):
            raise RunError("依赖目录不得包含运行目录。")
        manifest = read_json(directory / "manifest.json")
        name = manifest.get("UniqueID") if isinstance(manifest, dict) else None
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or name.casefold() in dependencies:
            raise RunError("依赖目录须包含有效且唯一的模组 ID。")
        if name.casefold() == "pathoschild.contentpatcher":
            raise RunError("请用 --content-patcher-dir 提供 Content Patcher。")
        dependencies[name.casefold()] = (name, directory, manifest.get("Version"))
    for required in required_mods:
        name = required["UniqueID"]
        minimum = tuple(map(int, required["MinimumVersion"].split(".")))
        supplied = dependencies.get(name.casefold(), (None, None, None))[2]
        if (not isinstance(supplied, str) or not re.fullmatch(r"\d+\.\d+\.\d+", supplied)
                or tuple(map(int, supplied.split("."))) < minimum):
            raise RunError(f"请用 --dependency-dir 提供 {name} {required['MinimumVersion']} 或更高的正式版本。")
    sessions = run_dir / "game-tests"
    sessions.mkdir(exist_ok=True)
    session = Path(tempfile.mkdtemp(prefix="test-", dir=sessions))
    mods = session / "Mods"
    shutil.copytree(patcher_dir, mods / "ContentPatcher")
    for name, directory, _ in dependencies.values():
        shutil.copytree(directory, mods / f"[Dependency] {name}")
    return session, exe, patcher["Version"]


def stage_test(run_dir, game_dir, patcher_dir, dependency_dirs=()):
    if (run_dir / "project.json").is_file():
        return stage_project(run_dir, game_dir, patcher_dir, dependency_dirs)
    report = read_json(run_dir / "report.json")
    module = report_module(report)
    source = verified_pack(run_dir, report, verify_archive=True)
    session, exe, version = prepare_session(run_dir, game_dir, patcher_dir, dependency_dirs,
                                            report["identity"].get("dependencies", ()))
    mods = session / "Mods"
    mod = mods / source.name
    for name in (*PACK_JSON, *asset_files(report, module)):
        target = mod / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, target)
    for name in companion_paths(report, module):
        target = mods / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source.parent / name, target)
    write_json(session / "session.json", {
        "module": module.KEY, "mod_id": report["identity"]["mod_id"], "content_patcher": version,
        "zip_sha256": report["zip_sha256"], "game_dir": str(game_dir),
        "export_targets": [target for target, _ in exports_for_run(module, report).values()],
    })
    return session, exe


def launch(session, exe):
    env = {key: value for key, value in os.environ.items() if not key.startswith("MOD_FACTORY_")}
    env["SMAPI_MODS_PATH"] = str(session / "Mods")
    print("请在游戏里使用测试存档。在 SMAPI 控制台执行以下命令。", flush=True)
    session_info = read_json(session / "session.json")
    print(f'  patch summary "{session_info["mod_id"]}"', flush=True)
    for target in session_info["export_targets"]:
        print(f"  patch export {target}", flush=True)
    return subprocess.run([str(exe)], cwd=exe.parent, env=env, check=False).returncode


def record_test(run_dir, args):
    if (run_dir / "project.json").is_file():
        from .project import project_lock
        with project_lock(run_dir):
            return record_project(run_dir, args)
    if getattr(args, "session", None):
        raise RunError("--session 只用于多模块项目。")
    report = read_json(run_dir / "report.json")
    module = report_module(report)
    pack_path = verified_pack(run_dir, report, verify_archive=True)
    export_specs = exports_for_run(module, report)
    paths = {name: getattr(args, name) for name in export_specs}
    missing = [f"--{name}" for name, path in paths.items() if path is None]
    if missing:
        raise RunError(f"{module.KEY} 模块需要 {'、'.join(missing)}。")
    flags = {name for option in MODULES.values() for name in (*option.EXPORTS, option.MANUAL_CHECK)}
    extra = [f"--{name}" for name in sorted(flags - paths.keys() - {module.MANUAL_CHECK}) if getattr(args, name) is not None]
    if extra:
        raise RunError(f"{module.KEY} 模块不用 {'、'.join(extra)}。")
    exports = {name: path.read_bytes() for name, path in paths.items()}
    assets = {name: (pack_path / name).read_bytes() for name in asset_files(report, module)}
    try:
        issues = module.check_exports(exports, report[module.PLAN_KEY], report["identity"], assets)
    except ValueError as error:
        issues = [str(error)]
    manual = getattr(args, module.MANUAL_CHECK) or "pending"
    evidence = {
        "module": module.KEY,
        "zip_sha256": report["zip_sha256"],
        "game_data": "failed" if issues else "passed" if exports else "pending",
        module.MANUAL_CHECK: manual,
        f"{module.MANUAL_CHECK}_source": "manual",
        "note": args.note,
        "issues": issues,
        "exports_sha256": {target: sha256(exports[name]) for name, (target, _) in export_specs.items()},
    }
    reports = run_dir / "game-tests"
    reports.mkdir(exist_ok=True)
    evidence_dir = Path(tempfile.mkdtemp(prefix="evidence-", dir=reports))
    for name, (_, filename) in export_specs.items():
        (evidence_dir / filename).write_bytes(exports[name])
    write_json(evidence_dir / "game-report.json", evidence)
    return evidence_dir, evidence, manual, module.MANUAL_LABEL


def project_snapshot(root, *, state=None):
    """只接受已发布的同一版 ZIP。解包白名单取自已检查的任务和文件清单。"""
    from .project import approval_digest
    from .project_plan import checked_assignments
    from .content import valid_mod_id
    from .provider import strict_json
    if state is None:
        state = read_json(root / "project.json")
    release = state.get("release")
    if (state["status"] != "built" or not release or not valid_mod_id(state["mod_id"])
            or release.get("archive_audit", {}).get("status") != "passed"
            or state.get("requirements", {}).get("sha256") != approval_digest(state)):
        raise RunError("请先通过当前版本的项目发布检查。")
    path = (root / release["zip"]).resolve()
    if path.parent != root.resolve() / "releases" or path.suffix != ".zip":
        raise RunError("项目 ZIP 须在 releases 目录中。")
    data = path.read_bytes()
    if sha256(data) != release["sha256"]:
        raise RunError("项目 ZIP 与发布记录不符。")
    nodes = checked_assignments(state["plan"], state["request"], state["mod_id"])
    prefix = f"[CP] {state['mod_id']}/"
    names = {prefix + name for name in PACK_JSON}
    exports = {}
    for node in nodes:
        names.update(prefix + name for name in (*node.asset_paths().values(), *node.generated()))
        names.update(node.companions())
        module = node.module
        exports[node.key] = (module.export_targets(node.spec, node.pack)
                             if hasattr(module, "export_targets") else module.EXPORTS)
    try:
        with ZipFile(BytesIO(data)) as archive:
            if set(archive.namelist()) != names or len(names) != len(archive.namelist()):
                raise RunError("项目 ZIP 中的文件列表与分工不符。")
            files = {name: archive.read(name) for name in sorted(names)}
    except BadZipFile as error:
        raise RunError("项目 ZIP 损坏。") from error
    for node in nodes:
        for slot, name in node.asset_paths().items():
            if sha256(files[prefix + name]) != state["assets"][node.bindings[slot]]:
                raise RunError(f"{node.key} 的包内素材不符。")
        for name, value in node.companions().items():
            if isinstance(value, str) and files[name] != files[prefix + value]:
                raise RunError(f"{node.key} 的运行时副本不符。")
    manifest = strict_json(files[prefix + "manifest.json"])
    layout = {}
    for targets in exports.values():
        for target, filename in targets.values():
            if target not in layout:
                layout[target] = f"{len(layout) + 1:03d}-" + filename
    return state, nodes, files, exports, layout, manifest.get("Dependencies", [])


def stage_project(root, game_dir, patcher_dir, dependency_dirs):
    state, _, files, _, layout, deps = project_snapshot(root)
    session, exe, version = prepare_session(root, game_dir, patcher_dir, dependency_dirs, deps)
    mods = session / "Mods"
    for filename, data in files.items():
        path = (mods / filename).resolve()
        if not path.is_relative_to(mods.resolve()):
            raise RunError("项目文件路径越界。")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)
    (session / "exports").mkdir()
    write_json(session / "session.json", {
        "module": "project", "mod_id": state["mod_id"], "content_patcher": version,
        "zip_sha256": state["release"]["sha256"], "game_dir": str(game_dir),
        "export_targets": list(layout), "export_files": layout,
    })
    return session, exe


def record_project(root, args):
    if not args.session:
        raise RunError("请用 --session 指定 launch 创建的试玩目录。")
    single_flags = {k for m in MODULES.values() for k in (*m.EXPORTS, m.MANUAL_CHECK)} - {"play"}
    if any(getattr(args, key, None) is not None for key in single_flags):
        raise RunError("多模块项目仅使用 --session、--play 和 --note 记录结果。")
    session = args.session.resolve()
    if session.parent != (root / "game-tests").resolve():
        raise RunError("试玩目录须属于当前项目。")
    info = read_json(session / "session.json")
    state, nodes, files, exports, layout, _ = project_snapshot(root)
    release = state["release"]
    if info.get("zip_sha256") != release["sha256"] or info.get("export_files") != layout:
        raise RunError("试玩记录与当前项目版本不符。请重新准备试玩。")
    prefix = f"[CP] {state['mod_id']}/"
    data = {target: (session / "exports" / filename).read_bytes() for target, filename in layout.items()}
    issues = []
    tasks = {}
    separate = tuple(n.pack["entry_id"] for n in nodes if n.module.KEY in ("shop", "time_rule"))
    for node in nodes:
        inputs = {flag: data[name] for flag, (name, _) in exports[node.key].items()}
        if not inputs:
            tasks[node.key] = "manual_only"
            continue
        assets = {name: files[prefix + name] for name in node.asset_paths().values()}
        try:
            # 独立商店任务会核对各自的条目。普通物品只核对自己直接写入的库存。
            options = {"separate_listings": separate} if node.module.KEY == "item" else {}
            errors = node.module.check_exports(inputs, node.spec, node.pack, assets, **options)
        except (TypeError, ValueError, KeyError, IndexError, AttributeError) as error:
            errors = [str(error)]
        tasks[node.key] = "failed" if errors else "passed"
        issues.extend(f"{node.key}　{error}" for error in errors)
    manual = args.play or "pending"
    checked = "failed" if issues else "passed" if data else "pending"
    evidence = {"module": "project", "zip_sha256": release["sha256"], "game_data": checked,
                "tasks": tasks, "play": manual, "play_source": "manual", "note": args.note, "issues": issues,
                "exports_sha256": {name: sha256(value) for name, value in data.items()}}
    directory = Path(tempfile.mkdtemp(prefix="evidence-", dir=root / "game-tests"))
    for name, value in data.items():
        (directory / layout[name]).write_bytes(value)
    write_json(directory / "game-report.json", evidence)
    release["checks"]["game"] = "failed" if issues else manual
    release["game_report"] = (directory / "game-report.json").relative_to(root).as_posix()
    release["game_report_sha256"] = sha256((directory / "game-report.json").read_bytes())
    write_json(root / "project.json", state)
    return directory, evidence, manual, "项目试玩"
