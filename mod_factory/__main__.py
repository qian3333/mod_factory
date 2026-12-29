import argparse
import getpass
import os
import re
import sys
from pathlib import Path

from . import game
from . import wiki
from .paths import workspace_root
from .wiki_index import sync as sync_wiki
from .project import project_command
from .project_plan import contract
from .content import identity, valid_mod_id, valid_text
from .image_description import check_description
from .modules import get_module, item, MODULES, report_module
from .provider import ChatProvider, ProviderError, endpoint_key, probe_model
from .runner import asset_files, build, json_text, read_json, Run, RunError, verified_pack, write_json


MODEL_CONFIG = None  # 测试或嵌入调用可指定独立配置文件。
LEGACY_MODULES = {
    "item": ("物品", "examples/four-legged-fish.txt"),
    "skin": ("物品换肤", "examples/tuna-skin.txt"),
    "recipe": ("制作配方", "examples/resin-torch-recipe.txt"),
}


def positive_version(value):
    if not re.fullmatch(r"(0|[1-9][0-9]{0,5})(\.(0|[1-9][0-9]{0,5})){2}", value):
        raise argparse.ArgumentTypeError("版本应为三段数字，例如 0.1.0。")
    return value


def api_options(parser):
    parser.add_argument("--base-url", default=os.environ.get("MOD_FACTORY_BASE_URL"))
    parser.add_argument("--model", default=os.environ.get("MOD_FACTORY_MODEL"))
    parser.add_argument("--timeout", type=int, default=120, help="每次模型请求的网络超时秒数")


def run_options(parser, *, price_constraints=True):
    api_options(parser)
    request = parser.add_mutually_exclusive_group(required=True)
    request.add_argument("--request", help="自然语言模组需求")
    request.add_argument("--request-file", type=Path, help="UTF-8 需求文件")
    parser.add_argument("--output", type=Path, help="运行记录与产物目录，默认使用工作区的 runs")
    parser.add_argument("--retries", type=int, choices=range(4), default=2, help="每个阶段的最大修复次数")
    if price_constraints:
        parser.add_argument("--require", action="append", default=[], help="物品价格约束，格式为 字段=值 或 物品键.字段=值")


def project_options(parser):
    ops = parser.add_subparsers(dest="operation", required=True)
    for name in ("new", "resume", "status", "asset", "answer"):
        op = ops.add_parser(name)
        op.add_argument("--project", type=Path, required=True, help="项目目录。新建时使用新路径。")
        if name in ("new", "resume"):
            api_options(op)
            # 先区分命令行参数和环境变量。只有前者能启用旧版补丁生成流程。
            op.set_defaults(base_url=None, model=None)
            op.add_argument("--local-compile", action="store_true",
                            help="强制在本地编译补丁。默认使用本地编译。若同时指定 --base-url 和 --model，"
                                 "省略此选项会额外调用模型生成物品、制作配方和换肤补丁，可能产生费用。")
            op.add_argument("--task-timeout", type=int, default=600, help="每次规划或任务尝试的最长秒数。")
            op.add_argument("--plan", type=Path, help="使用本地分工 JSON，跳过模型规划。")
        if name == "new":
            request = op.add_mutually_exclusive_group(required=True)
            request.add_argument("--request")
            request.add_argument("--request-file", type=Path)
            op.add_argument("--mod-id")
            op.add_argument("--retries", type=int, choices=range(4), default=2)
        if name in ("new", "asset"):
            op.add_argument("--asset", action="append", default=[], required=name == "asset", help="别名=本地路径")
        if name == "resume":
            op.add_argument("--retry", action="append", default=[], help="任务 ID、@plan 或 @service。")
        if name == "answer":
            op.add_argument("--text", required=True)
        if name == "status":
            op.add_argument("--settings", action="store_true", help="只显示方案中的设定、来源和引句。")


def parse_args(argv):
    from .hosted_admin import arguments as hosted_arguments
    parser = argparse.ArgumentParser(prog="mod-factory", description="用 AI 生成星露谷物语内容模组")
    parser.add_argument("--workspace", type=Path, help="指定配置、项目和 Wiki 缓存所在的目录")
    parser.add_argument("--knowledge", choices=("personal", "skills-only"), help="选择本地 Wiki 或仅使用 Skill")
    commands = parser.add_subparsers(dest="command", required=True)
    hosted_arguments(commands)
    web = commands.add_parser("workbench", help="启动本地浏览器工作台")
    web.add_argument("--port", type=int, default=8765, help="本地监听端口，默认 8765")
    web.add_argument("--workspace", type=Path, default=argparse.SUPPRESS, help="指定本地工作区")
    web.add_argument("--knowledge", choices=("personal", "skills-only"), default=argparse.SUPPRESS)
    web.add_argument("--projects", type=Path, help="项目所在目录，默认使用工作区的 runs")
    web.add_argument("--open", action="store_true", help="在浏览器中打开工作台")
    demo = commands.add_parser("demo", help="离线构建骷髅与蝙蝠地牢示例")
    demo.add_argument("--project", type=Path, help="新项目目录，默认存入工作区")
    probe = commands.add_parser("probe", help="测试文本模型连接")
    api_options(probe)
    catalog = commands.add_parser("modules", help="查看模块、素材规格和样例")
    catalog.add_argument("--module", choices=MODULES)
    knowledge = commands.add_parser("wiki", help="同步或检索本地 Modding Wiki 正文")
    ops = knowledge.add_subparsers(dest="operation", required=True)
    sync = ops.add_parser("sync", help="下载页面并重建本地索引")
    sync.add_argument("--source", choices=("mirror", "official"), default="mirror")
    ops.add_parser("status", help="查看本地版本、页数和来源")
    search = ops.add_parser("search", help="按中文需求或英文字段检索正文")
    search.add_argument("request")
    search.add_argument("--module", choices=MODULES)
    search.add_argument("--limit", type=int, default=5)
    project_options(commands.add_parser("project", help="规划、执行和恢复多模块项目"))
    brief = commands.add_parser("describe-image", help="生成独立的图片描述 JSON")
    run_options(brief, price_constraints=False)

    create = commands.add_parser("create", help="根据自然语言创建模组")
    run_options(create)
    create.add_argument("--module", choices=MODULES, default="item", help="内容模块，默认为 item")
    create.add_argument("--mod-id", required=True, help="唯一 ID，格式为作者.项目")
    create.add_argument("--author", help="显示的作者名，默认为 ID 的作者部分")
    create.add_argument("--version", type=positive_version, default="0.1.0")
    icons = create.add_mutually_exclusive_group()
    icons.add_argument("--icon", type=Path, help="已有的 16×16 PNG")
    icons.add_argument("--ai-icon", action="store_true", help="让文本模型生成像素网格")
    create.add_argument("--item-icon", action="append", default=[], help="按物品上传图标，格式为 物品键=PNG路径")
    create.add_argument("--asset", action="append", default=[], help="提供模块素材，格式为 素材键=路径")
    create.add_argument("--image-description", type=Path, help="关联独立图片描述 JSON")

    revise = commands.add_parser("revise", help="保留历史产物，按指定范围修改")
    run_options(revise)
    revise.add_argument("--from-run", type=Path, required=True)
    fields = sorted({field for module in MODULES.values() for field in module.PLAN_FIELDS})
    revise.add_argument("--allow", action="append", required=True, choices=fields)
    revise.add_argument("--entry", help="多物品模组中要修改的物品键")
    revise.add_argument("--version", type=positive_version, help="新版本号，默认增加修订号")

    launch = commands.add_parser("launch", help="准备独立 Mods 目录并启动 Windows SMAPI")
    launch.add_argument("--run", required=True, type=Path)
    launch.add_argument("--game-dir", required=True, type=Path)
    launch.add_argument("--content-patcher-dir", required=True, type=Path)
    launch.add_argument("--dependency-dir", action="append", default=[], type=Path, help="附加模组依赖的安装目录")
    launch.add_argument("--prepare-only", action="store_true", help="只准备测试目录")

    record = commands.add_parser("record-game", help="检查游戏导出的数据，并记录人工验收结果")
    record.add_argument("--run", required=True, type=Path)
    record.add_argument("--session", type=Path, help="项目试玩目录。将各项游戏导出文件放入该目录的 exports 子目录。")
    for flag in sorted({flag for module in MODULES.values() for flag in module.EXPORTS}):
        record.add_argument(f"--{flag}", dest=flag, type=Path)
    for flag in sorted({module.MANUAL_CHECK for module in MODULES.values()}):
        record.add_argument(f"--{flag}", choices=("passed", "failed", "pending"))
    record.add_argument("--note", default="")
    args = parser.parse_args(argv)
    if args.command == "project" and args.operation in ("new", "resume"):
        args.model_author = not args.local_compile and all(v and v.strip() for v in (args.base_url, args.model))
        if args.base_url is None:
            args.base_url = os.getenv("MOD_FACTORY_BASE_URL")
        if args.model is None:
            args.model = os.getenv("MOD_FACTORY_MODEL")
    return args


def read_model_config(path=None):
    try:
        config = read_json(path or MODEL_CONFIG or workspace_root() / "config.json")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise RunError("无法读取 config.json。请检查文件权限和 JSON 格式。") from None
    if not isinstance(config, dict):
        raise RunError("config.json 须为 JSON 对象。")
    for field in ("url", "apikey", "model"):
        if field in config and not isinstance(config[field], str):
            raise RunError(f"config.json 的 {field} 须为字符串。")
    keys = config.get("api_keys", {})
    if not isinstance(keys, dict) or any(not isinstance(v, str) for v in keys.values()):
        raise RunError("config.json 的 api_keys 须将服务地址映射到字符串。")
    return config


def configured_provider(args, *, interactive=True, config_path=None):
    config = read_model_config(config_path)
    url = (args.base_url or config.get("url", "")).strip()
    model = (args.model or config.get("model", "")).strip()
    if not url or not model:
        raise RunError("请在 config.json 中填写 url 和 model，或通过命令行提供模型地址和名称。")
    if not 1 <= args.timeout <= 600:
        raise RunError("模型超时须为 1 至 600 秒。")
    explicit = args.base_url if config_path is None and not config.get("url") else None
    api_key = endpoint_key(url, config, explicit_url=explicit)
    if api_key is None and interactive and sys.stdin.isatty():
        api_key = getpass.getpass("API Key（本地无鉴权服务可留空）: ")
    return ChatProvider(url, model, api_key, args.timeout,
                        disable_thinking=os.getenv("MOD_FACTORY_DEEPSEEK_THINKING") == "disabled")


def revise_input(args):
    source = args.from_run.resolve()
    report = read_json(source / "report.json")
    module = report_module(report)
    allowed = tuple(dict.fromkeys(args.allow))
    if any(field not in module.PLAN_FIELDS for field in allowed):
        raise RunError(f"{module.KEY} 模块可修改的字段为 {'、'.join(module.PLAN_FIELDS)}。")
    old = report["identity"]
    if not valid_mod_id(old["mod_id"]):
        raise RunError("来源模组 ID 无效。")
    pack = verified_pack(source, report)
    prior_plan = report[module.PLAN_KEY]
    if module is item and "entries" in prior_plan:
        if args.entry not in prior_plan["entries"]:
            raise RunError(f"多物品模组须用 --entry 选择 {'、'.join(prior_plan['entries'])}。")
    elif args.entry is not None:
        raise RunError("--entry 用于多物品模组。")
    old_parts = tuple(map(int, old["version"].split(".")))
    major, minor, patch = old_parts
    version = args.version or f"{major}.{minor}.{patch + 1}"
    if tuple(map(int, version.split("."))) <= old_parts:
        raise RunError("新版本须大于来源版本。")
    previous = {
        "path": source, "plan": prior_plan,
        "candidate": {name: read_json(pack / f"{name}.json") for name in ("manifest", "content")},
    }
    if "image_description" in report:
        previous["image_description"] = read_json(source / "image-description.json")
    return (
        module, identity(module, old["mod_id"], old["author"], version),
        {key: (pack / filename).read_bytes() for filename, key in asset_files(report, module, include_generated=False).items()},
        previous, allowed,
    )


def read_icons(args, module):
    if module.ICON is None and (args.icon or args.ai_icon or args.item_icon):
        raise RunError(f"{module.KEY} 模块使用原版产物图标。请省略图片参数。")
    if args.item_icon and (module is not item or args.icon):
        raise RunError("--item-icon 用于物品模块。使用 --icon 时省略此参数。")
    assets = getattr(module, "ASSETS", {})
    if args.asset and not assets:
        raise RunError(f"{module.KEY} 模块不使用 --asset。")
    if assets:
        images = {}
        for assignment in args.asset:
            key, separator, filename = assignment.partition("=")
            if not separator or key not in assets or not filename or key in images:
                raise RunError(f"--asset 须使用唯一的 素材键=路径。可用键为 {'、'.join(assets)}。")
            images[key] = Path(filename).read_bytes()
        if images.keys() != assets.keys():
            raise RunError(f"请用 --asset 提供以下素材 {'、'.join(assets.keys() - images.keys())}。")
        return images
    images = {None: args.icon.read_bytes()} if args.icon else {}
    for assignment in args.item_icon:
        key, separator, filename = assignment.partition("=")
        if not separator or not item.valid_key(key) or not filename or key in images:
            raise RunError("--item-icon 须为唯一的 物品键=PNG路径。")
        images[key] = Path(filename).read_bytes()
    return images


def run_build(args):
    request = read_request(args)
    description = None
    if args.command == "revise":
        module, settings, images, previous, allowed = revise_input(args)
        description = previous.get("image_description")
        image_mode = "reused"
        entry = args.entry
    else:
        author = args.author or args.mod_id.partition(".")[0]
        if not valid_mod_id(args.mod_id) or not valid_text(author, 80):
            raise RunError("模组 ID 使用作者.项目格式。作者名须为 1 至 80 字的单行文本。")
        module = get_module(args.module)
        settings = identity(module, args.mod_id, author, args.version)
        images = read_icons(args, module)
        if args.image_description:
            description = read_json(args.image_description)
            issues = check_description(description)
            if issues:
                raise RunError(" ".join(issues))
            if args.ai_icon and (description["width"], description["height"], description["transparent"]) != (16, 16, True):
                raise RunError("像素网格需要 16×16 透明图标描述。")
        previous, allowed, entry = None, (), None
        image_mode = "ai" if args.ai_icon else "uploaded" if images else "placeholder"
    if module is not item and args.require:
        raise RunError("--require 用于物品模块。")
    assets = getattr(module, "ASSETS", {})
    if module.ICON is None and not assets:
        image_mode = "none"
    requirements = item.price_requirements(args.require, entry) if module is item else ()
    for key, data in images.items():
        if assets:
            assets[key].validate(data)
        else:
            module.validate_asset(data)
    run = Run(args.output.resolve(), configured_provider(args), args.retries, module)
    print(f"运行目录 {run.path}", flush=True)
    report = build(run, request, settings, image_mode, images, previous, allowed, entry, requirements, description)
    if "setting_sources" in report:
        print(f"设定来源 {run.path / report['setting_sources']['record']}")
    if "not_synced" in report.get("wiki", {}).get("lookup_status", ()):
        print("本次运行缺少 Wiki 索引。运行 wiki sync 后，新运行可检索正文。", file=sys.stderr)
    if report["status"] != "built":
        raise RunError(report["message"])
    print(f"静态检查通过，游戏验收待完成。\nZIP {run.path / report['zip']}")
    return 0


def read_request(args):
    request = args.request_file.read_text(encoding="utf-8-sig") if args.request_file else args.request
    if not 1 <= len(request.strip()) <= 6000:
        raise RunError("请填写 1 至 6000 字的需求。")
    return request.strip()


def describe_image(args):
    request = read_request(args)
    run = Run(args.output.resolve(), configured_provider(args), args.retries, item)
    print(f"运行目录 {run.path}", flush=True)
    try:
        description = run.ask("image-description", {"request": request}, check_description)
    except (RunError, ProviderError, OSError) as error:
        run.trace("finished", status="failed", message=str(error))
        raise
    path = run.path / "image-description.json"
    write_json(path, description)
    run.trace("finished", status="described")
    print(path)


def list_modules(selected):
    if selected is None:
        print("\n".join(f"{key}\t{module.title if key not in LEGACY_MODULES else LEGACY_MODULES[key][0]}"
                        for key, module in MODULES.items()))
        return
    module = get_module(selected)
    details = {"module": selected, "contract": contract(module), "plan_fields": module.PLAN_FIELDS, "manual_check": module.MANUAL_CHECK,
               "export_flags": [f"--{name}" for name in module.EXPORTS]}
    if hasattr(module, "compile"):
        details.update(module.PLAN_CONTEXT["profile"])
        details["sample_request"] = module.request
        details["source"] = module.source
        details["dependencies"] = module.dependencies
        details["assets"] = {key: {"filename": spec.filename, "width": spec.width or None, "height": spec.height or None}
                             for key, spec in module.ASSETS.items()}
    else:
        details["title"], details["sample_request_file"] = LEGACY_MODULES[selected]
    print(json_text(details), end="")


def main(argv=None):
    args = parse_args(argv)
    overrides = {}
    if args.workspace is not None:
        overrides["MOD_FACTORY_WORKSPACE"] = str(args.workspace.expanduser().resolve())
    if args.knowledge is not None:
        overrides["MOD_FACTORY_KNOWLEDGE"] = args.knowledge
    if args.command == "hosted":
        overrides["MOD_FACTORY_KNOWLEDGE"] = "skills-only"
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)
    try:
        root = workspace_root()
        if args.command == "hosted":
            from .hosted_admin import run
            return run(root, args)
        if hasattr(args, "output") and args.output is None:
            args.output = root / "runs"
        if args.command == "workbench":
            from .workbench import serve
            return serve(args.projects or root / "runs", MODEL_CONFIG or root / "config.json", args.port, args.open)
        if args.command == "demo":
            from .workbench import Workbench
            app = Workbench(root / "runs", MODEL_CONFIG or root / "config.json")
            directory, state = app.demo(args.project.resolve() if args.project else None)
            print(json_text({"project": str(directory), "status": state["status"], "release": state.get("release")}), end="")
            return int(state["status"] != "built")
        if args.command == "wiki":
            if args.operation == "sync":
                result = sync_wiki(args.source)
            elif args.operation == "search":
                result = wiki.search(args.request, args.module, args.limit)
            else:
                result = wiki.status()
            print(json_text(result), end="")
            return 0
        if args.command == "project":
            if not 1 <= getattr(args, "task_timeout", 1) <= 86400:
                raise ValueError("任务时限须为 1 至 86400 秒。")
            return project_command(args, configured_provider, read_request)
        if args.command == "probe":
            probe_model(configured_provider(args))
            print("模型连接通过。")
            return 0
        if args.command in {"create", "revise"}:
            return run_build(args)
        if args.command == "modules":
            list_modules(args.module)
            return 0
        if args.command == "describe-image":
            describe_image(args)
            return 0
        if args.command == "launch":
            session, exe = game.stage_test(args.run.resolve(), args.game_dir.resolve(), args.content_patcher_dir.resolve(), args.dependency_dir)
            print(f"测试目录 {session}", flush=True)
            return 0 if args.prepare_only else game.launch(session, exe)
        evidence_dir, evidence, manual, manual_label = game.record_test(args.run.resolve(), args)
        print(f"游戏数据 {evidence['game_data']}，{manual_label} {manual}。\n记录 {evidence_dir}")
        return int(evidence["game_data"] == "failed" or manual == "failed")
    except (RunError, ProviderError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"错误 {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("运行已取消。", file=sys.stderr)
        return 130
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


if __name__ == "__main__":
    raise SystemExit(main())
