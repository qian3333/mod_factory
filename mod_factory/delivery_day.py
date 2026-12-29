"""从任务原话核对寄信日。只检查明确的日历日期和信件任务。"""
import re

from .modules.story import SEASONS
from .scene_conditions import QUOTED
from .schedule_evidence import number


SEASON = {label: key for key, label in SEASONS.items()}
PREVIOUS = {"Spring": "Winter", "Summer": "Spring", "Fall": "Summer", "Winter": "Fall"}
DATE = re.compile(r"^请?(?:让玩家|玩家|给玩家)?[在于]?(?:([春夏秋冬])(?:季|天)?第?|第)"
                  r"(\d{1,2}|[一二三四五六七八九]|[一二]?十[一二三四五六七八九]?)[日天]")
SEND = re.compile(r"^(?:当晚|晚上)?(?:睡觉|入睡)(?:之后|后)(?:寄出|发出|寄信)(?:一封)?(?:任务信|委托信|$)")
RECEIVE = re.compile(r"^(?:早上|早晨|清晨|上午)?(?:让玩家|玩家|向玩家|给玩家)?(?:可以|可|能)?"
                     r"(?:收到|接到|接取|提供|读信接[取到]?)(?:一[份项条封个])?"
                     r"(?:…|讨伐[^后不]{0,20}?|交付|寻物|到访)?(?:任务|委托)(?!的?(?:奖励|报酬))")


def delivery_day_issues(key, spec, quotes):
    if spec.get("offer", "letter") != "letter":
        return []
    dates = set()
    for quote in quotes:
        # 跳过台词、相对日期和无法区分寄出与送达的表述。
        for clause in re.split(r"[，,。；;！？!?\n]", QUOTED.sub("…", quote)):
            clause = "".join(clause.split())
            match = DATE.match(clause)
            if not match or re.search(r"或|也许|大约|最好|尽量|改为|改成|不要|不能|禁止", clause):
                continue
            season = SEASON.get(match[1])
            day = number(match[2])
            if not 1 <= day <= 28:
                continue
            action = clause[match.end():]
            if RECEIVE.match(action):
                if day == 1:
                    season, day = PREVIOUS.get(season), 28
                else:
                    day -= 1
            elif not SEND.match(action):
                continue
            dates.add((season, day))

    days = {day for _, day in dates}
    seasons = {season for season, _ in dates if season}
    if len(days) != 1 or len(seasons) > 1:
        return []
    day, = days
    season = next(iter(seasons), None)
    if spec.get("day") == day and (season is None or spec.get("season") == season):
        return []
    expected = f"season={season}、day={day}" if season else f"day={day}"
    return [f"{key} 的任务信日期与原文不符。day 指睡觉寄信的日期。玩家次晨收信接任务。请填写 {expected}。"]
