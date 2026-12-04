import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .content import FORMAT
from .modules import MODULES, report_module
from .runner import PACK_JSON, asset_files, companion_paths, read_json, RunError, sha256, verified_pack, write_json


def exports_for_run(module, report):
    if hasattr(module, "export_targets"):
        return module.export_targets(report[module.PLAN_KEY], report["identity"])
    return module.EXPORTS


def stage_test(run_dir, game_dir, patcher_dir, dependency_dirs=()):
    report = read_json(run_dir / "report.json")
    module = report_module(report)
    source = verified_pack(run_dir, report, verify_archive=True)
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
    for required in report["identity"].get("dependencies", ()):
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
        "module": module.KEY, "mod_id": report["identity"]["mod_id"], "content_patcher": patcher["Version"],
        "zip_sha256": report["zip_sha256"], "game_dir": str(game_dir),
        "export_targets": [target for target, _ in exports_for_run(module, report).values()],
    })
    return session, exe


def launch(session, exe):
    env = {key: value for key, value in os.environ.items() if not key.startswith("MOD_FACTORY_")}
    env["SMAPI_MODS_PATH"] = str(session / "Mods")
    print("请在游戏里使用测试存档。在 SMAPI 控制台执行以下命令。", flush=True)
    session_info = read_json(session / "session.json")
    module = report_module(session_info)
    print(f'  patch summary "{session_info["mod_id"]}"', flush=True)
    for target in session_info.get("export_targets", [target for target, _ in module.EXPORTS.values()]):
        print(f"  patch export {target}", flush=True)
    return subprocess.run([str(exe)], cwd=exe.parent, env=env, check=False).returncode


def record_test(run_dir, args):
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
