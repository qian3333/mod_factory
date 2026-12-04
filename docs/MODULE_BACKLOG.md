# 内容模块与试玩用例待办

此清单记录各模块的玩法、素材和验收样例。[工作流路线图](../TODO.md)列出工作台的开发优先级。

调研以 PC 版 1.6 系列为基线。范围覆盖原版玩法、1.6 更新内容、模组开发接口和已发布的代表性模组。逐个实现模块，每个模块先做一个可以在游戏里验证的样例。 [游戏内容索引](https://stardewvalleywiki.com/Stardew_Valley_Wiki) · [官方 1.6 更新记录](https://www.stardewvalley.net/stardew-valley-1-6-update-full-changelog/) · [模组开发索引](https://stardewvalleywiki.com/Modding:Index)

## 新 NPC 的对话、送礼与行动

当前六个真实模型用例中，物品、配方、NPC 和地牢已生成 ZIP。任务和地图停在规划阶段。四个 ZIP 中的五份清单和四份 Content Patcher 补丁已通过格式校验，游戏内表现仍待确认。 [六个试玩用例](../examples/playtests/README.md)

NPC 模块的首个扩展示例是让阿澜区分初见和日常对话，并对不同礼物作出不同反应。 复用她现有的精灵表、立绘和公交站驻点。这样能单独验证社交行为。 [当前 NPC 实现](../mod_factory/modules/story.py) · [阿澜的原始需求](../examples/playtests/requests/03-npc.txt)

### 先做 NPC 对话和送礼

- [x] **向规划器声明社交字段。** 单模块和项目规划均已接入性别、日常台词和逐件礼物的喜好与回应。旧版驻点方案仍可读取和校验。
- [x] **用同一角色 ID 生成社交数据。** 原版物品可分为五档喜好。编译器同时生成角色资料、对白和个人喜好。未列出的物品沿用游戏判定。[NPC 社交条件](https://stardewvalleywiki.com/Modding:NPC_data) · [礼物喜好格式](https://stardewvalleywiki.com/Modding:Gift_taste_data)
- [ ] **单独验收这个模块。** 固定方案已能生成可试玩 ZIP。离线测试覆盖两种礼物的 ID、档位、专属回应、重复喜好和错误导出。真实模型拆解与游戏导出仍待验证。[阿澜用例](../examples/playtests/README.md#阿澜的日常对白与送礼)
- [ ] **在同一起点比较两种送礼结果。** 用两个相同的普通日测试存档，分别送紫水晶和石头，检查物品扣除、回应和好感变化。过夜读档后检查好感是否保留。再次聊天应使用日常台词。分别记录生成、静态校验和游戏内验收结果。

### 行动逻辑的实现状态

本轮将角色组、多人演出、剧情进度和日程放在同一个项目中。双胞胎用例沿用阿澜，加入阿潮和原版威利。以下四项已接入项目生成器，游戏内表现待实测。[组合用例及运行方法](../examples/playtests/README.md#一次创建双胞胎夫妻或好友)

- [x] **1　角色关系。** 一次创建双胞胎、夫妻或好友组。每人有独立的素材、对白和日程。新角色与原版村民可分别使用不同称呼，例如阿澜称威利为师父，威利称阿澜为徒弟。
- [x] **2　剧情联动。** 检查原版剧情观看记录。选项可改变玩家与不同演员的好感，并让原版或新村民在指定天数内回应一次。永久分支仍可解锁后续事件、对白和信件。
- [x] **3　任务进度。** 支持调查点、到访、交付、讨伐和寻物归还。支持单线委托，也可在完成一项委托后同时发放多项委托。
- [x] **4　日程与物品。** 支持季节、日期、星期、好感和雨天日程。住所和站点可引用本包地图，礼物偏好可引用本包物品或鱼。春季专用路线可以限制在春季。

「潮线课」使用同一份需求串起四项玩法。固定方案可离线打包，真实模型规划和游戏表现待验。[中文需求](../examples/playtests/requests/shoreline.txt) · [运行方法](../examples/playtests/README.md#潮线课)

下表保留早期用例与验收目标。自定义怪物已有独立的 C# 源码，编译及玩法扩展仍列在怪物条目。玩家恋爱与婚后生活、坐骑、精通和全新天气类型仍待开发。[模块清单](MODULES.md)

| 顺序 | 待开发能力 | 第一个可玩的验收目标 |
|---|---|---|
| 2 | 多地点 NPC 日程。固定站点方案兼容首版五个站点。`routes` 可使用地图 ID、项目地点和坐标，按季节、星期或雨天出发。 | 离线检查时间、项目地图站位及日程导出。游戏内待观察出发、抵达、折返和雨天驻站。[阿澜的晴雨日程](../examples/playtests/README.md#阿澜的晴雨日程) |
| 3 | 通用 NPC 互动。允许交谈、询问和条件选项引用已有或本包新建的角色 ID。保留原版角色已有对白。 | 分别对阿澜和一位原版 NPC 添加「询问潮汐」选项。满足好感条件时出现。取消后恢复操作，再交谈仍然可用。 |
| 4 | 多步剧情。让模型规划角色、移动、对白、玩家选择和结局，再编译成游戏事件。检查角色引用和分支目标。 | 阿澜走近玩家并提问。两个答案分别进入不同结局。验证两条分支、跳过剧情后恢复操作，以及重进地图时的一次性奖励。 |
| 5 | 随机事件。为剧情增加抽取时机、地点、天气、概率和冷却天数，记录上次触发日期。 | 雨夜首次进入公交站时有 20% 概率遇见阿澜，每晚只抽一次，触发后冷却七天。先用 0% 和 100% 验证两端，再用固定随机输入检查 20% 的边界。跨日读档后冷却应继续生效。 |
| 6 | 自定义怪物行动。用一个 SMAPI 怪物类型承载巡逻、追击、蓄力、冲刺和冷却。由 AI 配置感知范围、状态转换与时间，沿用已有刷怪模块放置敌人。 | 玩家靠近时怪物停止巡逻并蓄力。冲刺遇墙停止，冷却结束才能再次冲刺。击败和离开地图后都应停止执行该怪物的动作。 |
| 7 | 跨模块组合。为物品、角色、事件和任务提供稳定引用。打包前指出缺失引用或重复 ID。 | 先验证「原版材料制作自定义物品」，再连接「新 NPC 发任务 → 交付 → 获得自定义物品」。重载后任务进度应保留，重复交谈不能再领奖。 |

每项先完成独立样例，再加入组合用例。日程和剧情优先使用游戏的数据格式。自定义怪物在可编译并启动 SMAPI 模组的游戏环境中验收。 [日程格式](https://stardewvalleywiki.com/Modding:Schedule_data) · [事件指令](https://stardewvalleywiki.com/Modding:Event_data) · [FTM 自定义怪物说明](https://github.com/Esca-MMC/FarmTypeManager#custom-monster-classes)

### 同期修复现有试玩用例

- [ ] **任务日期。** 规划器的 `day` 字段已标明默认模式是睡觉寄信日，`meeting` 是会面日。后续用原始需求重跑第 4 例，方案应填春 4，春 5 收到任务信。
- [ ] **地图需求。** 将第 5 例的「保持安静」改成「沿用地图默认声音，本例只测往返和碰撞」。保留原句作为规划回归用例，检查规划器能否区分环境偏好与必须实现的音频要求。
- [ ] **待澄清状态。** 当运行状态为 `needs_input` 时，让 `--check-run` 显示模型的问题和停止阶段。保留一个真正的补丁校验失败用例，检查两种反馈是否可区分。

## 已有基础与待验收内容

- [x] **物品模块。** 将已有物品流程接入模块化检查。通过旧命令和旧运行的回归测试。
- [x] **多物品方案。** 支持独立 ID、独立图标、分店上架和仅注册。支持按物品键修改并保留其它条目。通过模拟测试。
- [x] **物品价格检查。** 模型提取原文中的固定价格。程序检查方案是否符合提取结果和 `--require` 约束。模拟测试覆盖需求为 180 金、方案填 250 金。
- [x] **需求拆解与世界概述。** 模型先拆解需求，再据此规划。两个阶段共用星露谷世界概述。运行目录保存 `intent.json`。
- [x] **生成 Skill 匹配。** 模型按目标搜索当前模块的本地 Skill 目录。规划加载入选 Skill。报告记录匹配理由和实际加载的 Skill。
- [x] **皮肤模块。** 目标清单包含七种原版物品。每次用提供的 PNG 替换一个 16×16 区域。
- [x] **制作配方模块。** 用支持表中的原版物品新增单条制作配方。支持默认和技能等级解锁。通过模拟构建、修改和验收记录测试。
- [ ] **游戏内验收。** 用真实文本模型生成单件物品、多件物品、换肤和制作配方内容包。准备物品与皮肤所需的 PNG。检查分店购买、仅注册条目、皮肤外观和配方实际消耗与产量。

34 个内容模块已注册，详见 [模块清单](MODULES.md)。下文保留各模块的游戏内验收和后续扩展。界面、时钟和自定义怪物需要编译对应的运行时。现有组合包括物品与配方、鱼种与库存，以及阿澜的交付任务和奖励鱼。 [Cornucopia 项目](https://github.com/MizuJakkaru/Cornucopia/blob/main/README.md)

## 人物、故事与进度

- [ ] **NPC。** 先新增一名可对话的角色。检查出现场景、精灵、立绘和基础对白。后续扩展日程、送礼与好感。 [NPC 数据](https://stardewvalleywiki.com/Modding:NPC_data) · [Ridgeside Village 作者文档](https://github.com/Rafseazz/Ridgeside-Village-Mod/blob/main/RSVDocumentationForModders.md)
- [ ] **对白与关系。** 先给现有 NPC 增加一段按好感变化的对白。用满足和不满足条件的存档分别验证。后续扩展送礼反应、约会、婚姻和室友。 [对白文档](https://stardewvalleywiki.com/Modding:Dialogue) · [Canon-Friendly Dialogue Expansion](https://www.nexusmods.com/stardewvalley/mods/2544?tab=description)
- [ ] **自定义事件。** 先做一段进地图时触发的演出。检查触发条件、演出步骤和结束状态。 [事件数据](https://stardewvalleywiki.com/Modding:Event_data)
- [ ] **时间规则。** 先做一条只在指定时段或日期生效的规则。分别验证边界内外。NPC 日程由 NPC 模块调用这类条件。全局时钟倍率另列在运行时扩展。 [游戏状态查询](https://stardewvalleywiki.com/Modding:Game_state_queries) · [NPC 日程](https://stardewvalleywiki.com/Modding:Schedule_data)
- [ ] **任务与特殊订单。** 先做一个交付任务。检查领取、目标进度、提交、奖励和重复领取。后续增加时限和特殊订单。 [任务数据](https://stardewvalleywiki.com/Modding:Quest_data) · [特殊订单](https://stardewvalleywiki.com/Modding:Special_orders)
- [ ] **信件与信息。** 先做一封满足条件后送达的信，检查附件和重复投递。后续覆盖电话、电视、秘密纸条和书籍。 [模组开发索引](https://stardewvalleywiki.com/Modding:Index)
- [ ] **节日与活动。** 先做一个指定日期开放的活动。检查活动开始、结束和奖励。后续扩展节日地图、商店和摊位。 [官方 1.6 更新记录](https://www.stardewvalley.net/stardew-valley-1-6-update-full-changelog/) · [Stardew Valley Expanded](https://www.nexusmods.com/stardewvalley/mods/3753)
- [ ] **收集与解锁。** 先做一组可提交物品的收集目标。检查提交记录、奖励和解锁结果。后续扩展社区中心献祭、博物馆和游戏内里程碑。 [Unlockable Bundles](https://www.nexusmods.com/stardewvalley/mods/17265) · [Stardew Aquarium](https://www.nexusmods.com/stardewvalley/mods/6372)

## 物品、农场与经济

- [ ] **扩展配方。** 验收首版厨房配方与原版菜肴。后续支持新增食物增益和更多解锁方式。 [配方数据](https://stardewvalleywiki.com/Modding:Recipe_data)
- [ ] **作物与树木。** 先做一株可种可收的作物。检查种子引用、季节、生长阶段和产物。后续覆盖果树、野生树和巨型作物。 [模组开发索引](https://stardewvalleywiki.com/Modding:Index) · [Cornucopia](https://github.com/MizuJakkaru/Cornucopia/blob/main/README.md)
- [ ] **加工机。** 先做一种原料到一种产物的规则。检查错误原料、处理用时、产出与领取。后续覆盖批量、品质和副产物。 [加工机数据](https://stardewvalleywiki.com/Modding:Machines) · [Cornucopia - Artisan Machines](https://www.nexusmods.com/stardewvalley/mods/24842?tab=files)
- [ ] **商店与经济。** 将现有固定金币上架扩展到独立的库存规则。先做条件商品，验证可买与不可买两种状态。后续覆盖限购、以物易物和自定义商店。 [商店数据](https://stardewvalleywiki.com/Modding:Shops)
- [ ] **畜牧。** 先新增一种可入住已有棚舍的家畜。检查购买条件、棚舍、成长和产物。 [家畜数据](https://stardewvalleywiki.com/Modding:Animal_data)
- [ ] **宠物与坐骑。** 先新增一个宠物品种。检查获取、外观和存档重载。后续评估行为、宠物装备和坐骑。 [1.6 模组迁移指南](https://stardewvalleywiki.com/Modding:Migrate_to_Stardew_Valley_1.6) · [Pets Enhanced](https://github.com/SunkenLace/PetsEnhancedMod)
- [ ] **钓鱼与养鱼。** 鱼种、钓获条件与商店引用已通过离线组合测试。下一步在测试存档购买与钓获同种鱼，核对时段和天气。鱼饵、钓具、蟹笼和鱼塘留待后续。[组合用例](../examples/playtests/README.md#四条腿鱼既能买又能钓) · [钓鱼数据](https://stardewvalleywiki.com/Modding:Fish_data) · [Stardew Aquarium](https://www.nexusmods.com/stardewvalley/mods/6372)
- [ ] **工具、武器与装备。** 先新增一件使用原版行为的装备。检查获取、装备和数值生效。后续覆盖工具升级、饰品、附魔和特效。 [模组开发索引](https://stardewvalleywiki.com/Modding:Index) · [Archery](https://github.com/Floogen/Archery/releases)

## 地图、环境与表现

- [ ] **地图与区域。** 先新增一个小地图。检查地图块、碰撞、入口及返回路径。后续覆盖农场类型、世界地图、交通和地图之间的传送。 [地图文档](https://stardewvalleywiki.com/Modding:Maps) · [Stardew Valley Expanded](https://www.nexusmods.com/stardewvalley/mods/3753)
- [ ] **家具与可摆放装饰。** 先新增一件家具，检查尺寸、摆放和存档重载。随后覆盖壁纸、地板和围栏。 [模组开发索引](https://stardewvalleywiki.com/Modding:Index)
- [ ] **建筑与升级。** 先做一栋可建造的小屋。检查建造条件、占地、门和内部地图。后续覆盖建筑升级和室内装修。 [建筑数据](https://stardewvalleywiki.com/Modding:Buildings)
- [ ] **可交互内容。** 先在地图放一个可点击的交互点。检查入口、条件、效果及重复触发。 [地图动作](https://stardewvalleywiki.com/Modding:Maps) · [触发动作](https://stardewvalleywiki.com/Modding:Trigger_actions)
- [ ] **采集、矿点与资源分布。** 先指定一个地点生成某种采集物。检查有效区域、季节、刷新和数量。后续扩展矿点和矿层分布。 [Farm Type Manager](https://www.nexusmods.com/stardewvalley/mods/3231?BH=0)
- [ ] **天气与环境。** 先调整一个区域的原版天气出现条件。检查区域切换、天气触发和结束。全新天气类型评估现有框架。 [区域规则](https://stardewvalleywiki.com/Modding:Location_contexts) · [Cloudy Skies](https://www.nexusmods.com/stardewvalley/mods/23135?tab=description)
- [ ] **扩展皮肤。** 按目标类型支持物品贴图、立绘、角色精灵、玩家服装或家具变体。检查尺寸、帧数、替换区域和游戏内外观。 [Alternative Textures 作者指南](https://github.com/Floogen/AlternativeTextures/wiki/Creating-a-Content-Pack) · [Fashion Sense 作者指南](https://github.com/Floogen/FashionSense/wiki)
- [ ] **音乐与音效。** 先为新地点添加一段自有音乐。检查资源路径、播放时机、离开地点时的切换和循环。后续覆盖环境音、音效和点唱机。 [音频文档](https://stardewvalleywiki.com/Modding:Audio) · [Stardew Valley Expanded](https://www.nexusmods.com/stardewvalley/mods/3753)

## 框架与运行时扩展

需要游戏内运行逻辑的模块，先比较可用的内容包接口、专用框架和 SMAPI C# 实现。每次只接入一条经过验证的路线。先固定版本和依赖。 [内容包框架索引](https://stardewvalleywiki.com/Modding:Content_pack_frameworks) · [SMAPI 项目](https://github.com/Pathoschild/SMAPI)

- [ ] **敌人。** 先新增一个敌人并在指定位置生成。检查生成条件、攻击行为、击败和掉落。 [Custom Monsters](https://www.nexusmods.com/stardewvalley/mods/45642?tab=description)
- [ ] **矿层与地牢。** 在地图和敌人模块可用后，先做一层可进入、可退出的战斗区域。检查刷怪、完成条件和奖励。 [地图文档](https://stardewvalleywiki.com/Modding:Maps) · [Custom Monsters](https://www.nexusmods.com/stardewvalley/mods/45642?tab=description)
- [ ] **技能、职业与成长。** 先做一套经验来源和一个等级奖励。检查经验累积、奖励触发和存档重载。后续覆盖职业、精通和能力。 [官方精通更新](https://www.stardewvalley.net/stardew-valley-1-6-update-full-changelog/) · [SpaceCore](https://github.com/spacechase0/StardewValleyMods/tree/develop/framework/SpaceCore) · [Yet Another Cooking Skill](https://www.nexusmods.com/stardewvalley/mods/22681?tab=description)
- [ ] **库存和自动化。** 先支持一种机器或一个容器流程。检查输入输出、满箱、重复运行和重载。后续扩展批量制作与多容器连接。 [Automate](https://github.com/Pathoschild/StardewMods/blob/stable/Automate/docs/README.md) · [Better Crafting](https://www.nexusmods.com/stardewvalley/mods/11115?pubDate=20250222&tab=files)
- [ ] **游戏界面与操作。** 先做一个可开关的信息面板或按键操作。检查键鼠、手柄和窗口切换。后续覆盖 HUD、小地图和游戏内配置。 [NPC Map Locations 作者指南](https://github.com/bouhm/stardew-valley-mods/blob/main/NPCMapLocations/docs/author-guide.md) · [Generic Mod Config Menu](https://github.com/spacechase0/StardewValleyMods/tree/develop/framework/GenericModConfigMenu)
- [ ] **全局规则与平衡。** 先做全局时钟倍率规则。检查场景切换、暂停和恢复。后续扩展难度和数值平衡。 [TimeSpeed](https://github.com/cantorsdust/StardewMods/blob/master/TimeSpeed/docs/README.md)
- [ ] **小游戏。** 先做一个带开始和结算的短活动。检查开始、退出、奖励和返回主玩法。 [Custom Crane Game 源码目录](https://github.com/aedenthorn/StardewValleyMods/tree/master/CustomCraneGame)

## 模块共用能力与验收细节

- [x] **将图片描述做成独立模块。** `describe-image` 生成可单独编辑的图片描述 JSON，记录主体、轮廓、视角、配色、风格、尺寸和透明背景。生成命令可关联该文件，程序保留导入的图片。
- [ ] **图像生成服务。** 后续评估支持图片输出的模型接口。用独立的图片描述生成候选图。用户选用后，按目标素材规格处理并入包。
- [ ] **扩展需求与方案检查。** 将物品价格检查扩展到物品名称、商店和获取条件。补充多物品价格归属的真实模型验收。缺少可靠关联时，允许用户确认方案。
- [ ] **素材规格与本地化。** 为精灵表、地图和音频分别定义可检查的规格。检查文本键、变量和语言回退。 [SMAPI 翻译 API](https://stardewvalleywiki.com/Modding:Modder_Guide/APIs/Translation) · [地图文档](https://stardewvalleywiki.com/Modding:Maps)
- [ ] **依赖、冲突和版本。** 检查必需依赖、目标游戏版本、重复 ID 和相交的补丁。对已建成的模组补测更新前后的存档。 [Content Patcher 作者指南](https://github.com/Pathoschild/StardewMods/blob/stable/ContentPatcher/docs/author-guide.md) · [SMAPI 兼容性列表](https://smapi.io/mods)
- [ ] **组合检查。** 先做「原版材料制作自定义物品」，检查配方引用和实际产物。再做「新 NPC 发任务，任务奖励新物品」和「种子可购买，作物能收获，收获物可加工」。检查引用、触发顺序和奖励。 [Stardew Valley Expanded](https://www.nexusmods.com/stardewvalley/mods/3753) · [Cornucopia](https://github.com/MizuJakkaru/Cornucopia/blob/main/README.md)
- [ ] **多人和存档回归。** 对涉及进度、地图或库存的模组，检查主机和农场帮手各自看到的状态。验证重连、存档重载和版本迁移。 [SMAPI 多人 API](https://stardewvalleywiki.com/Modding:Modder_Guide/APIs/Multiplayer)
