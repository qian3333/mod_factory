"""从仓库根目录运行 python -m examples.playtests.run。"""

import argparse
import sys
from pathlib import Path

from mod_factory import __main__ as cli
from mod_factory.content import check_fields, check_plan
from mod_factory.modules import get_module, item
from mod_factory.runner import RunError, read_json, sha256, verified_pack


SUITE = Path(__file__).resolve().parent


def create_args(case):
    args = ["create", "--module", case["module"], "--mod-id", case["mod_id"],
            "--request-file", str(SUITE / "requests" / (case["request"] + ".txt")),
            "--output", str(Path("runs/playtests") / case["request"])]
    if "icon" in case:
        args.extend(["--icon", str(SUITE / "assets" / case["icon"])])
    for key, name in case.get("assets", {}).items():
        args.extend(["--asset", f"{key}={SUITE / 'assets' / name}"])
    return args


def check_inputs(case):
    args = cli.parse_args(create_args(case))
    cli.read_request(args)
    module = get_module(args.module)
    inputs = cli.read_icons(args, module)
    assets = {}
    for key, data in inputs.items():
        if key is None:
            module.validate_asset(data)
        else:
            spec = module.ASSETS[key]
            spec.validate(data)
            assets[spec.filename] = data
    plan = {"description": "用例素材检查", **case["expect"]}
    issues = check_plan(module, {"status": "ready", module.PLAN_KEY: plan})
    if not issues and hasattr(module, "validate_assets"):
        issues = module.validate_assets(plan, assets)
    if issues:
        raise ValueError(" ".join(issues))
    return inputs


def check_run(case, directory, inputs):
    report = read_json(directory / "report.json")
    module = get_module(case["module"])
    if report.get("module") != module.KEY or report["identity"]["mod_id"] != case["mod_id"]:
        raise ValueError("运行目录与所选用例不符。")
    pack = verified_pack(directory, report)
    if sha256((directory / report["zip"]).read_bytes()) != report["zip_sha256"]:
        raise ValueError("ZIP 与构建记录不符。")
    plan = report[module.PLAN_KEY]
    specs = module.asset_specs(plan, report["identity"])
    if module is item:
        entries = item.entries(plan)
        if len(entries) != 1:
            raise ValueError("此用例只需要一种商品。")
        key, plan = next(iter(entries.items()))
        inputs = {key: inputs[None]}
    issues = check_fields(plan, case["expect"], module.KEY)
    for key, data in inputs.items():
        filename = specs[key]["icon"]
        if (pack / filename).read_bytes() != data:
            issues.append(f"{filename} 与用例素材不符。")
    if issues:
        raise ValueError(" ".join(issues))


def main():
    cases = read_json(SUITE / "cases.json")
    parser = argparse.ArgumentParser(description="检查测试素材、生成单个用例或核对已有产物。")
    parser.add_argument("case", choices=cases, nargs="?", help="用例编号 1 至 6")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--create", action="store_true", help="调用配置的文本模型生成模组")
    mode.add_argument("--check-run", type=Path, help="离线核对指定运行目录的产物")
    args = parser.parse_args()
    if (args.create or args.check_run) and not args.case:
        parser.error("请指定一个用例编号。")
    for number in ([args.case] if args.case else cases):
        case = cases[number]
        try:
            inputs = check_inputs(case)
            if args.create:
                return cli.main(create_args(case))
            if args.check_run:
                check_run(case, args.check_run, inputs)
                print(f"{number} {case['module']} 产物符合用例，游戏行为仍需实测。")
            else:
                print(f"{number} {case['module']} 输入检查通过。")
        except (KeyError, OSError, RunError, ValueError) as error:
            print(f"用例 {number} 失败。{error}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
