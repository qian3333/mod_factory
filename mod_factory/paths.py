"""安装资源和用户可写目录。"""
import os
import sys
from pathlib import Path


PACKAGE = Path(__file__).resolve().parent
PACKAGED_RESOURCES = PACKAGE / "resources"
ROOT = PACKAGED_RESOURCES if PACKAGED_RESOURCES.is_dir() else PACKAGE.parent


def knowledge_mode():
    mode = os.getenv("MOD_FACTORY_KNOWLEDGE", "personal")
    if mode not in ("personal", "skills-only"):
        raise ValueError("MOD_FACTORY_KNOWLEDGE 须为 personal 或 skills-only。")
    return mode


def workspace_root():
    selected = os.environ.get("MOD_FACTORY_WORKSPACE")
    if selected:
        return Path(selected).expanduser().resolve()
    # 从已有检出启动时继续使用原项目。切勿从任意启动目录寻找凭据。
    if ROOT == PACKAGE.parent and (ROOT / "pyproject.toml").is_file() and (
        (ROOT / "config.json").is_file() or (ROOT / "runs").is_dir() or (ROOT / ".wiki-cache").is_dir()
    ):
        return ROOT
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / "ModFactory"
