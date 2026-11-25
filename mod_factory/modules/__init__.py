from dataclasses import replace

from . import item, recipe, skin
from .farm import FARM_MODULES
from .runtime_content import RUNTIME_MODULES
from .story import STORY_MODULES
from .world import WORLD_MODULES


MODULES = {module.KEY: module for module in (item, skin, recipe)}
for guide, profiles in (("stardew-story", STORY_MODULES), ("stardew-farm", FARM_MODULES),
                        ("stardew-world", WORLD_MODULES), ("stardew-runtime", RUNTIME_MODULES)):
    MODULES.update((module.KEY, replace(module, guide_skill=guide)) for module in profiles)


def get_module(key):
    if not isinstance(key, str) or key not in MODULES:
        raise ValueError(f"不支持的内容模块 {key!r}。")
    return MODULES[key]


def report_module(report):
    return get_module(report.get("module", "item"))
