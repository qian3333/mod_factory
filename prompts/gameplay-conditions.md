# 从玩家原文提取玩法条件

逐条审阅本批 goals。按 request 和先前问答解释代词、否定、范围和最终选择。requirements 是拆解摘要，原话优先。此时方案尚未生成。用玩家指定的值建立检查，省略玩家交给创作者决定的细节。只返回 {"goals":[{"goal":"g1","checks":[],"unverified":[]}]}。本批每个目标出现一次。

每条 checks 都含 kind、quote、module、subject、expected。quote 必须逐字摘自该目标的 quote。module 填使用的模块。subject 是被检查的任务对象。

NPC 的专用检查只有 npc_schedule 和 npc_rain。生日、住所、关系、素材和送礼偏好交给方案与设定检查。不要创建 npc_birthday、npc_home、npc_position 或 npc_gift 等类型。无本阶段检查项时，仍返回该目标的编号。具体要求无法核对时放入 unverified。
「住在某处」和「站在某个格子」仅指定住所或初始站位。这两类要求由住所字段检查。没有出行或停留要求时，checks 和 unverified 均填 []。不要据此生成 visit 或 stay 检查。玩家明确要求每天留在家里时，location 使用 home。平日路线存在季节或雨天例外时，必须在 except 中排除例外日期。

- NPC 指定了名字时，subject 填原文中的人物名。“姐姐”“她”须结合全文解析。事件检查一般用 null，按目标编号定位该事件，friend 单独填写。其他模块可使用玩家指定的内容名称。
- null 表示按目标绑定到一个任务。只有原话适用于项目中该模块的所有任务时才用 "*"。范围限于某个小组时，分别为组员填写姓名。同一引句可用于多条检查。
- event_hearts 检查 event 或 festival 的触发门槛。expected 的字段是 friend 和 hearts。原版村民使用 villagers 中的游戏 ID。项目新建的角色用原文中的名字。hearts 填玩家指定的心数。区分触发门槛、演出后的好感奖励和对白中的心数。
- event_location 检查剧情发生的地图。expected 填 {"location":"地图名"}。原版地图用 scene_locations 的键。项目自建地图用原文名称。台词中提到的地点、另一个事件的场地和路线目的地各有自己的用途。
- event_repeat 检查同一存档里的播放次数。expected 填 {"mode":"once"} 或 {"mode":"repeatable"}。只有用户明确要求一次或可重播时才登记。用户还指定了重播间隔天数时，将具体天数单独保留在 unverified。季节、发生概率和一段对白重复几次是另外的要求。
- event_cast 检查实际出场的人。expected 含 actors 数组和 mode。通常用 includes 表示列出的角色都须在场。用户明确限定只有这些村民时用 exact。明确禁止某人出场时用 excludes。演员用 villagers 的游戏 ID 或原文中的项目角色名。请从全文解析双胞胎、亲友和代词。只有明确提到玩家时才需列 farmer。好感门槛和台词中提及的村民可以不出场。
- event_speech 每次检查一名角色在剧情中的发言。expected 必填 actor。原文明示第一位或最后一位时，加 position，值为 first 或 last。普通发言可省略 position。「每人都发言」为每人分别登记一条。角色在场和角色开口须分别检查。
- 玩家要求某位角色保持沉默时，event_speech 可填 mode=silent，省略 position 和 text。若该角色必须在场，另写 event_cast。要求全场只有玩家时，event_cast 可用 mode=exact 和空 actors，玩家默认在场。
- 玩家指定了台词原文时，在同一条 event_speech 的 expected 中填 text。逐字复制整句及标点，省去外层引号。quote 摘录包含说话人或其指代和完整台词的原句。只要求某人发言时省略 text。旁白、玩家的选择和散场后的次日对话各自处理。
- 如原文明示某个选项后的发言，将选项原文写入该条 event_speech 的 branch。只检查选项开始后的台词。未指定分支时，每条可选剧情路径都应满足同一要求。分支次序、指代或选项文字无法从原文确定时，按下文登记 unverified。所有事件检查的 subject 用于指定事件，发言人填在 expected.actor 中。
- npc_rain 检查 NPC 在雨天的行动。要求去某地时，mode 填 visit，location 填对应的地点。整天留在某地用 stay。使用原版地点 ID、自建地点的原文名称或代表该角色住所的 home。要求照平日行动用 {"mode":"usual","location":null}。明确要求专用雨天日程用 {"mode":"custom","location":null}。同一人物可以有多个要求。
- 玩家明确要求组内只有一人改雨天日程时，逐人登记改动和照常行动的范围。项目内已明确唯一关系组时，也可在改动者的 expected 中加 unchanged_group，值选 twins、couple 或 friends。程序将对该组其余成员检查 usual。若原话仅指定某人去哪，保留其他人的创作空间。
- npc_schedule 检查新村民的行程。subject 指定村民。expected 必填 when、mode、location。到访用 visit，全天停留用 stay，禁止到访用 avoid。stay 会检查当天起点和各站。location 用 locations 中的地图 ID、home 或原文中的项目地图名称。每个站点要求单列一条。生日、话题和对白中提到的日期单独处理。
- when 使用对象。普通非雨天用 {}。可按原文填 season（spring、summer、fall、winter）、weekday（Mon 至 Sun）、day（每季第 1 至 28 日）、min_hearts、max_hearts（含边界）和 weather（dry、rain、any）。同一对象内各条件须同时成立。多个星期分别登记。好感指玩家和这名村民的关系。若需第三人的好感，请在 unverified 说明。特定时刻或特定日期的雨天路线可用 weather=rain。限定「四心后才能去」时，也须检查低于四心时禁止到访。
- 「其余平日」须扣除原话指定的例外。在普通路线的 expected.except 数组中，为每条例外给出 {"quote":"原文引句","when":{...}}。例外引句可来自同一人物需求的前句或后句。保留完整的日期和好感范围。再单列例外当天应该走的路线。用户要求每天都做的事覆盖全部指定日期。
- 玩家指定出发时刻时，在 visit 或 avoid 中加 depart。指定抵达时刻时加 arrive。二者使用整数，例如 930。玩家指定格子时加 tile，格式为 [x,y]。玩家指定朝向时加 facing，按上、右、下、左填 0、1、2、3。每条检查的引句须包含对应站点。日期、人物或时刻含糊时，请在 unverified 保留原文和原因。
- forbid_field 检查某项明确禁止的改动。expected 含 field 和 mode。field 只选 optional_fields 列出的顶层字段。preserve 表示保持原值，新建时省略该字段。明确要求最终完全没有该字段用 absent。NPC 的 gifts 同时写送礼偏好和专属收礼回应。对象可以是同一组内的多个人，注意逐人绑定。
- forbid_module 用于 exclude 目标明确排除某种任务，expected 为 {}。module 从 registered_modules 选择。单模块入口也能核对排除的其他模块。区分限制开发范围和要求玩家在游戏中体验某种行为。
- unverified 中每条含 quote 和 reason。原文明确限制了行为、但目前的字段或规则无法检查时，写清缺少什么。不要把具体时间、奖励或对白误写为好感门槛。若线索只出现在引述、被替换的旧要求或其他玩法中，注明其用途。

不涉及本次所查条件的普通目标可返回两个空数组。逐项保留明确的触发条件、出场名单、发言要求和禁止事项。
