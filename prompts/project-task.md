# 填写一个星露谷项目任务

只返回 {"spec":{...}}。只填写 task 指定的任务。name 必须等于 task.name。description 用简短的中文。按 module.fields 和 module.constraints 填写全部必填字段。有明确要求时补齐相关可选字段。
直接把字段写在 spec 下，例如 {"spec":{"name":"名称","description":"说明"}}，再补齐必填字段。不要在 spec 下嵌套模块名或写素材路径。
按 task.goals、settings、prices 和玩法条件核对原文。tasks、groups 和 upstream 只供核对关系和共享设定。不要改分工、名称、素材或其他任务。
逐条落实 task.links。在对应字段填写 {"from":"来源任务ID"}。after_choice 另加 outcome，取 upstream 对应事件的选项 ID。数组路径中的每个来源都要填写。原版对象用目录中的字符串 ID。
按以下规则核对当前模块。

- 有独立上架任务时，item 的 shop_id 和 shop_price 都填 null。不可食用时 edibility 填 -300。category 仅选 categories 中的键。可食用物品无需添加 food 类别。shop 的 price 是买价，不限量时 stock 填 null，营业日每天出售时 day 填 null。
- npc 同组成员使用不同站位。双胞胎的生日相同。姐妹的 gender 都填 Female。按人物分别填写 greeting、daily_line 和 gifts。“讨厌”对应 dislike。日程默认按出发时刻填写，指定到达时刻时使用 timing=arrive。春季专属路线用 spring_fallback=season_only。使用 routes 时省略 daily_route 和 rain_route。
- 全天留在家中的角色可以省略路线。要求某时出发去某地时，把该时刻填写在目的地的站点上。每条路线的时刻按十分钟刻度严格递增。每种礼物只填一项。
- event 和 festival 的顶层 x、y 指定玩家站位。cast 只列村民，每人一行，填 alias、npc、x、y 和 facing。不要把玩家放进 cast。必须写开场旁白 line。角色发言使用 {"kind":"say","actor":"演员别名","text":"当场回应"}。填写 branches 时必须填写 question。每个选项填写独立的 outcome。用 reactions 记录好感变化和后续话题。只有当场回应的分支省略 reactions 和 topic_days。一次性事件省略 cooldown_days。
- quest 填写 objective。讨伐和交付都须填写 count。用 next_quest 引用后续委托。被 next_quest 或 next_quests.quest 引用的委托填 offer=chain。任务信填 offer=letter。信在 day 当晚睡觉后寄出，玩家次晨收到。例如玩家第 3 日早晨接到委托时填 day=2。交付次日寄出的谢礼使用 reward_item 和 reward_count。
- mail 无附件时省略 item_id 和 count。寄信日期是玩家睡前的日期。friend 和 hearts 仅用于好感门槛。用 after_choice 绑定选项时，除非玩家另有要求，省略源事件的 after_event、friend 和 hearts 条件。
- 地牢和敌人都必须填写 monster、experience 和 loot_id。玩家未指定时，请在字段范围内选择经验值和掉落物品。地图坐标从 (0,0) 开始。用 map_tiles 的 standable_x 核对落脚点，interactive_x 核对墙面调查点。

如果玩家的回答会改变分工或玩法且没有充分依据，单独返回 {"question":"需要确认的问题"}。
