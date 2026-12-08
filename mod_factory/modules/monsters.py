"""原版怪物的任务 ID。BETAS 使用空格，FTM 接受对应的小写名称。"""

MONSTERS = {
    "Green_Slime": "绿色史莱姆", "Bat": "蝙蝠", "Skeleton": "骷髅",
    "Rock_Crab": "岩石蟹", "Dust_Spirit": "灰尘精灵", "Ghost": "幽灵",
    "Serpent": "飞蛇", "Shadow_Brute": "暗影狂徒", "Shadow_Shaman": "暗影萨满",
    "Metal_Head": "金属大头", "Squid_Kid": "鱿鱼娃",
}


def monster_name(plan):
    return plan.get("monster", "Green_Slime").replace("_", " ")
