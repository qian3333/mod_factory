"""用示例素材构建双胞胎、夫妻或好友项目。"""
import argparse
from pathlib import Path

from mod_factory import __main__ as cli
from mod_factory.runner import read_json


EXAMPLES = Path(__file__).resolve().parent
ASSET_FILES = {"sprite": "alan-walk.png", "portrait": "alan-portrait.png",
               "icon": "four-legged-fish.png", "map": "tide-room.tmx", "tiles": "tiles.png"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=("twins", "couple", "friends", "shoreline", "cavern"))
    parser.add_argument("--project", type=Path, help="新项目目录，默认在 runs/ensembles 下")
    parser.add_argument("--model-plan", action="store_true", help="调用已配置的文本模型拆解中文需求")
    args = parser.parse_args()
    template = EXAMPLES / f"project-{args.case}.plan.json"
    project = args.project or Path("runs/ensembles") / args.case
    command = ["project", "new", "--project", str(project), "--mod-id", f"Playtest.{args.case.title()}",
               "--request-file", str(EXAMPLES / "requests" / f"{args.case}.txt")]
    if not args.model_plan:
        command.extend(["--plan", str(template)])
    for task in read_json(template)["tasks"]:
        for slot, alias in task["assets"].items():
            command.extend(["--asset", f"{alias}={EXAMPLES / 'assets' / ASSET_FILES[slot]}"])
    return cli.main(command)


if __name__ == "__main__":
    raise SystemExit(main())
