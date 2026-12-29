---
name: stardew-story
description: 规划 NPC、对白、剧情事件、日期活动、独立信件、任务和捐赠订单。读信接任务只选 quest。任务信由 quest 自动寄出。另寄独立信件才选 mail。
---

# 人物与剧情

- 新 NPC 的选项话题写入 `topics`。已有角色的选项用 `dialogue.answers`。把取消写成普通选项及回应。
- 单来宾演出可以使用 `guest`。多人演出用 `cast` 指定演员、别名与起始格。新旧角色可以同场。分别用 `actor` 指定发言、转向或移动的人。主线和分支共用同一组演员。每个保存进度的选项须有唯一 `outcome`。后续任务用 `after_choice` 引用选项。[事件指令](https://stardewvalleywiki.com/Modding:Event_data)
- 指定“每晚只抽一次”时，填写剧情的天气、时间与 `chance`。只有要求再次触发时才填 `cooldown_days`。日期循环使用游戏日。
- 任务可由信件、会面或完成前一任务触发。独立填写交付、到访、讨伐目标。串联委托时，前一任务用 `next_quest` 引用后一任务，后者选 `offer=chain`。[任务字段](https://stardewvalleywiki.com/Modding:Quest_data)

- 使用支持的角色和地点 ID。选择已有的图块作为出场位置。
- 区分进入地点触发、睡觉后投递和星期对白。保留日期和时间要求。
- 玩家读信接任务时，只建一个 `quest` 目标。把寄信和接取条件都归到这个目标。使用 `offer=letter`。信件正文填入 `description`。模块会自动写入任务信和投递触发。不要为同一封信另建 `mail`。
- 另寄独立信件时才用 `mail`。无物品附件时省略 `item_id` 和 `count`。有物品附件时同时填写这两个字段。`friend` 和 `hearts` 只设置好感门槛。[信件格式](https://stardewvalleywiki.com/Modding:Mail_data)
- 任务信和独立信件的 `season`、`day` 指睡觉寄信的日期。玩家次晨收信。
  - 玩家指定寄信日时，直接填写该日。春季第 4 天睡觉后寄出，填写 `season="Spring"` 和 `day=4`。
  - 玩家指定收信日或可接任务的日期时，填写前一天。春季第 3 日提供讨伐任务，填写 `season="Spring"` 和 `day=2`。每季有 28 天。
  - 会面任务按会面日填写。连锁任务不填日期。
- 保留用户指定的台词、材料数量和奖励。单次发放使用模块提供的触发方式。
- 模块范围以 `profile.scope` 为准。报告缺少的分支、日程或触发条件。
- 新角色的初见台词填入 `greeting`，日常台词填入 `daily_line`。若需求指定性别，填写 `gender`。
- 用 `gifts` 写每种礼物的物品 ID、喜好和普通日回应。项目可用 `{"from":"tidefish"}` 引用新鱼或新物品。[礼物喜好](https://stardewvalleywiki.com/Modding:Gift_taste_data)
- 每人建一个 `npc` 任务。项目的 `groups` 登记本包角色之间的双胞胎、配偶或好友关系。新角色和原版村民的双向称呼写入 `contacts`。每条记录只给原版亲友字典添加该新角色。[角色数据](https://stardewvalleywiki.com/Modding:NPC_data)
- 用 `routes` 表达季节、日期、星期和雨天路线。星期或每季日期可加 `min_hearts`，由游戏根据任一玩家的好感选路。春季路线仅适用春季时选 `spring_fallback=season_only`。每站写时刻、目的地、坐标和朝向。例如“8 点出发去镇上，17 点出发回家”只需两站，第一站填 800 和 Town，第二站填 1700 和住所。省略出发地和推测的到达时间。玩家要求按时到达时填 `timing=arrive`。[日程格式](https://stardewvalleywiki.com/Modding:Schedule_data)
- 要衔接原版剧情，从 `after_event` 清单选原版事件 ID。选项中的 `reactions` 可改变玩家与村民的好感或触发临时谈话。台词放在该村民的专属话题键，`topic_days=0` 表示当天。[事件命令](https://stardewvalleywiki.com/Modding:Event_data) · [限时话题](https://stardewvalleywiki.com/Modding:Dialogue#Conversation_topics)
- 寻物委托使用 `kind=lost`，指定失物、拾取格和收件村民。完成后同时发多项委托用 `next_quests`，每个目标均为 `offer=chain`。[任务字段](https://stardewvalleywiki.com/Modding:Quest_data)
