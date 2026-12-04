# 从玩家原文提取玩法条件

逐条审阅本批 goals。按 request 和先前问答解释代词、否定、范围和最终选择。requirements 是拆解摘要，原话优先。此时方案尚未生成。用玩家指定的值建立检查，省略玩家交给创作者决定的细节。只返回 {"goals":[{"goal":"g1","checks":[],"unverified":[]}]}。本批每个目标出现一次。

每条 checks 都含 kind、quote、module、subject、expected。quote 必须逐字摘自该目标的 quote。module 填使用的模块。subject 是被检查的任务对象。

- NPC 指定了名字时，subject 填原文中的人物名。“姐姐”“她”须结合全文解析。事件检查一般用 null，按目标编号定位该事件，friend 单独填写。其他模块可使用玩家指定的内容名称。
- null 表示按目标绑定到一个任务。只有原话适用于项目中该模块的所有任务时才用 "*"。范围限于某个小组时，分别为组员填写姓名。同一引句可用于多条检查。
- event_hearts 检查 event 或 festival 的触发门槛。expected 的字段是 friend 和 hearts。原版村民使用 villagers 中的游戏 ID。项目新建的角色用原文中的名字。hearts 填玩家指定的心数。区分触发门槛、演出后的好感奖励和对白中的心数。
- npc_rain 检查 NPC 在雨天的行动。要求去某地时，mode 填 visit，location 填对应的地点。整天留在某地用 stay。使用原版地点 ID、自建地点的原文名称或代表该角色住所的 home。要求照平日行动用 {"mode":"usual","location":null}。明确要求专用雨天日程用 {"mode":"custom","location":null}。同一人物可以有多个要求。
- 玩家明确要求组内只有一人改雨天日程时，逐人登记改动和照常行动的范围。项目内已明确唯一关系组时，也可在改动者的 expected 中加 unchanged_group，值选 twins、couple 或 friends。程序将对该组其余成员检查 usual。若原话仅指定某人去哪，保留其他人的创作空间。涉及具体出发时间、某季的雨天例外等本批规则表达不了的限制，另记 unverified。
- forbid_field 检查某项明确禁止的改动。expected 含 field 和 mode。field 只选 optional_fields 列出的顶层字段。preserve 表示保持原值，新建时省略该字段。明确要求最终完全没有该字段用 absent。NPC 的 gifts 同时写送礼偏好和专属收礼回应。对象可以是同一组内的多个人，注意逐人绑定。
- forbid_module 用于 exclude 目标明确排除某种任务，expected 为 {}。module 从 registered_modules 选择。单模块入口也能核对排除的其他模块。区分限制开发范围和要求玩家在游戏中体验某种行为。
- unverified 中每条含 quote 和 reason。原文明确限制了行为、但目前的字段或规则无法检查时，写清缺少什么。不要把具体时间、奖励或对白误写为好感门槛。若线索只出现在引述、被替换的旧要求或其他玩法中，注明其用途。

不涉及本次所查条件的普通目标可返回两个空数组。保留明确的禁止事项，以及心数、雨天等线索的去向。
