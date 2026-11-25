# 模块首版与统一验收

当前命令行注册了 34 个内容模块。每次 `create` 选择一个模块。首版范围以表格为准。表格中的游戏内观察项仍需在测试存档确认。

```powershell
uv --no-cache run python -X utf8 -m mod_factory modules
uv --no-cache run python -X utf8 -m mod_factory modules --module npc
```

模块详情列出字段、示例需求、素材键、尺寸、依赖和验收参数。使用 `--asset 素材键=路径` 导入表中素材。`item` 和 `skin` 继续使用原来的 `--icon` 和 `--item-icon`。

## 拆任务前怎样确定职责

下方四张表列出所有注册模块当前负责的玩法与写入范围。规划时还要为**这次需求中的每个任务**落实到具体商品、库存行、地图格或文件。两个任务都编辑同一张游戏数据表时，可以各写不同条目。若它们想写同一个条目，规划器应先确认由谁负责。字段、枚举和必需素材以模块代码为准。[注册表](../mod_factory/modules/__init__.py) · [派工与故障处理设计](PROJECT_WORKFLOW.md#派工前检查任务分工)

| 用户想做的事 | 怎样选模块 |
|---|---|
| 在威利店里卖新物品，或让新鱼可以钓到 | 只出售新普通物品可交给 `item`。同一种新鱼既能钓又能买时，`fish` 登记鱼种，`shop` 用 `item_id: {"from":"鱼种任务ID"}` 引用它。调度器先生成鱼，再生成库存。 |
| 某件商品在指定日、指定时段上架 | `shop` 支持日期，`time_rule` 支持时段。若要求同一行库存同时满足两个条件，当前两个独立规则无法保证结果。保留这个能力缺口。 |
| 发信让玩家把石头交给罗宾 | `quest` 已生成任务、任务信和投递触发。只有额外寄一封带物品附件的独立信时，才派给 `mail`。 |
| 新地图里刷史莱姆，并给首次击败奖励 | 若需求符合 `dungeon` 的范围，由它负责地图、传送、刷怪和奖励。只建地点用 `map`，只在支持的原版地点刷怪用 `enemy`。 |
| 用相邻箱子给小桶供料 | `automation` 已包含小桶配方。只增加加工规则时选 `machine`。同一条规则只分配给一个任务。 |
| 同一个包既显示 HUD 又改变时钟 | `interface` 与 `balance` 都写 `.Runtime` 附属包及同一个配置文件，当前配置一次选择一种模式。该组合需要专门的运行时适配。 |

## 扩展模块时怎样核对文档

先确定目标游戏版本和所用框架。用 Wiki 核对游戏读取的字段、默认值和生效条件。用框架作者文档核对补丁写法。在用例中保留来源、预期的游戏数据和玩家能观察的结果。

下表记录星露谷 1.6 中四条腿鱼的字段依据。

| 核对项 | 实现与验收依据 |
|---|---|
| 鱼的身份与价格 | `Data/Objects` 登记一种鱼，保存显示名称、贴图和基础出货价。示例把基础出货价设为 40 金，把购买价设为 100 金。测试分别读取两个字段。[Wiki 物品数据](https://stardewvalleywiki.com/Modding:Objects) · [Wiki 商店数据](https://stardewvalleywiki.com/Modding:Shops) |
| 垂钓条件 | `Data/Locations` 的 `Beach → Fish` 条目指定夏季。`Data/Fish` 的同名键指定雨天、难度和时段。9:00 可以钓，16:00 起不能用普通鱼饵钓到。地点条目的 0.4 是其中一次概率判定，单次抛竿还受其他判定影响。[Wiki 鱼种数据](https://stardewvalleywiki.com/Modding:Fish_data) · [Wiki 地点数据](https://stardewvalleywiki.com/Modding:Location_data) |
| 商店引用 | `Data/Shops` 用 `TargetField: ["FishShop","Items"]` 定位威利的库存列表。库存行有独立的 `Id`，其 `ItemId` 与海滩钓获条目指向同一个 `(O)` 物品。常规营业日不限量时省略 `Condition` 和 `AvailableStock`。[Wiki 商店示例](https://stardewvalleywiki.com/Modding:Shops#Examples) · [Content Patcher 作者的 EditData 说明](https://github.com/Pathoschild/StardewMods/blob/stable/ContentPatcher/docs/author-guide/action-editdata.md) |

自动测试从最终 ZIP 读取四张游戏数据表的补丁，并逐字节核对输入图标。游戏内验收使用测试存档，对照游戏实际加载的数据购买和钓获该鱼。[组合用例与试玩步骤](../examples/playtests/README.md#四条腿鱼既能买又能钓)

## 生成与验收

```powershell
uv --no-cache run python -X utf8 -m mod_factory create --module npc --mod-id Demo.BusStopNpc --request '新增住在公交站 4,5 的栖林。夏季第 7 日出生。对白为今天的风很舒服。' --asset 'sprite=游戏素材目录\npc.png' --asset 'portrait=游戏素材目录\portrait.png'
```

1. 用模块详情中的 `sample_request` 或 `sample_request_file` 发起生成。检查 `intent.json`、`plan.json` 和 `report.json`。
2. 用打印的运行目录启动 SMAPI。需要附加框架时，每个框架传一个 `--dependency-dir`。
3. 按表检查游戏内行为。对有导出参数的模块，执行程序打印的 `patch export` 命令。
4. 用 `record-game` 传入对应的导出文件和人工结果。新模块的人工参数为 `--play passed` 或 `--play failed`。

```powershell
$ModRun = '.\runs\run-替换为实际目录'
$GameDir = 'C:\路径\Stardew Valley'
$ContentPatcherDir = Join-Path $GameDir 'Mods\ContentPatcher'
uv --no-cache run python -X utf8 -m mod_factory launch --run $ModRun --game-dir $GameDir --content-patcher-dir $ContentPatcherDir
uv --no-cache run python -X utf8 -m mod_factory record-game --run $ModRun --characters 'C:\路径\characters.json' --play passed
```

对于只记录人工结果的模块，省略导出参数。报告中的 `game_data` 会保留 `pending`，人工结果单列。ZIP 中有多个模组目录时，测试或安装时使用全部目录。

## 人物、故事和进度

| 模块 | 首版范围 | 游戏内观察 | 本模块负责写入 |
|---|---|---|---|
| `npc` | 公交站常驻 NPC。提供 64×128 精灵表和 64×64 立绘。 | 在指定格子出现。能对话并显示立绘。 | `Data/Characters`，新角色的行走图、立绘、对白和日程。默认日程固定在公交站指定格。 |
| `dialogue` | 现有 NPC 的星期及好感对白。 | 指定星期对话。在不同好感存档对比。 | `Characters/Dialogue/{村民}` 中的星期与好感键。对象限现有村民清单。 |
| `event` | 进入原版地点触发一幕文字剧情。 | 触发一次。结束后玩家恢复操作。 | `Data/Events/{地点}` 中的一幕文字事件。地点限公交站与鹈鹕镇。 |
| `time_rule` | 现有商店按时段开放一个商品。 | 对比时段内外的商品与库存。 | `Data/Shops` 中该店的一条时段库存。商品限已支持的原版物品。 |
| `quest` | 信件发放原版物品交付任务。 | 读信接任务，交付物品后领取金币。检查重复领取。 | `Data/Quests`、`Data/mail` 和 `Data/TriggerActions`。同一任务自带发信与投递触发。 |
| `mail` | 指定日期后的物品附件信。 | 确认投递、附件数量和重复投递。 | `Data/mail` 和 `Data/TriggerActions`。信中附原版物品。 |
| `festival` | 指定日和时段的单幕活动。 | 日期内触发、日期外不触发、只发一次奖励。 | `Data/Events/{地点}` 中带日期、时段和奖励的一幕事件。 |
| `collection` | 罗宾捐赠点的原版特别订单。 | 订单出现。提交正确物品及数量后结算。 | `Data/SpecialOrders` 和 `Strings/SpecialOrderStrings`。使用罗宾既有捐赠点。 |

## 物品、农场和经济

| 模块 | 首版范围 | 游戏内观察 | 本模块负责写入 |
|---|---|---|---|
| `item` | 普通物品登记与固定价商店上架。 | 名称、图标、库存购买。 | `Data/Objects`、物品贴图，以及可选的 `Data/Shops` 固定价库存。可在一个任务中登记多件商品。 |
| `recipe` | 一条制作配方。材料使用原版清单，项目中的产物也可引用本包的普通物品。 | 解锁、材料消耗、产量。 | `Data/CraftingRecipes` 的一条配方。`create` 的材料与产物使用原版物品清单。`project` 支持 `item → recipe`。 |
| `cooking` | 一条默认解锁的厨房配方。 | 在厨房学习和制作。对比消耗及产物。 | `Data/CookingRecipes` 的一条厨房配方。限定两种不同原版食材和一种原版菜肴。 |
| `crop` | 皮埃尔出售的种子。复用原版防风草生长贴图。 | 买种、按季节播种、成熟和收获。 | `Data/Objects` 的种子、`Data/Crops`、种子贴图和 `Data/Shops` 库存。收获物取自原版清单。 |
| `machine` | 原版小桶新增一条加工规则。 | 拒绝测试用的错误原料。用正确原料生产。 | `Data/Machines` 中原版小桶的一条加工规则。 |
| `shop` | 在现有商店上架。日期和每日限量可分别指定。 | 检查购买价。指定了日期或库存时，再检查日期和限购。 | `Data/Shops` 中的一行库存。商品可取原版支持清单，或在项目中引用 `fish` 任务。 |
| `animal` | 住鸡舍且产蛋的动物。提供精灵表和商店图标。 | 购买入住、成年、产蛋和重载。 | `Data/FarmAnimals` 的新动物、动物贴图和商店预览图。鸡舍与产物用原版内容。 |
| `pet` | 一种猫外观品种。提供 128×256 精灵表和 16×16 图标。 | 新档选择或玛妮领养。重载后保留外观。 | `Data/Pets` 的猫品种、猫贴图和领养图标。 |
| `fish` | 新增一个有水域、季节、时段和天气条件的鱼种。 | 用普通鱼竿检查条件内钓获和条件外排除。 | `Data/Objects` 中的鱼、`Data/Fish`、`Data/Locations` 的钓获条目和鱼图标。 |
| `weapon` | 一把使用原版挥砍的剑，从探险家公会购买。 | 购买、装备、挥砍和伤害区间。 | `Data/Weapons`、剑贴图和 `Data/Shops` 的公会库存。 |

## 地图、素材和环境

| 模块 | 首版范围 | 游戏内观察 | 本模块负责写入 |
|---|---|---|---|
| `map` | 小地图、入口和返回传送。 | 能进入、行走和返回，出入口无传送循环。 | `Data/Locations`、新地图资源和两张地图的传送格。每个入口有明确坐标。 |
| `furniture` | 一格装饰家具。 | 购买、室内外摆放及读档重载。 | `Data/Furniture`、家具贴图和 `Data/Shops` 的皮埃尔库存。 |
| `building` | 一栋罗宾建造的 3×2 小屋。 | 菜单显示、耗材、占地、进门和离开。 | `Data/Buildings` 和建筑外观。室内复用原版棚屋。 |
| `interaction` | 现有 Buildings 图块的点击消息。 | 指定格子显示消息。其他格子保持原有行为。 | `Strings/StringsFromMaps` 的消息和指定地图格的 `Buildings.Action` 属性。 |
| `forage` | 指定地图与季节的原版采集物。 | 刷新后在符合条件的地点找到物品。 | `Data/Locations` 中指定地点的 `Forage` 条目。 |
| `weather` | 山谷默认区域的指定日期天气。 | 对比指定日期与相邻日期。用普通日期验收。 | `Data/LocationContexts` 中 `Default` 的天气规则，并调整该规则的列表位置。 |
| `skin` | 替换原版金枪鱼图标。 | 物品和目标像素。 | `Maps/springobjects` 上金枪鱼的 16×16 区域。 |
| `portrait` | 替换一个 NPC 的完整六格立绘。 | NPC 对话中的立绘。 | `Portraits/{村民}` 整张立绘。对象限现有村民清单。 |
| `music` | 指定原版地图的循环音乐。 | 进入、播放、离开和切换。 | `Data/AudioChanges` 的曲目、音频文件和 `Data/Locations` 中指定地点的 `MusicDefault` 字段。 |

地图素材须为有限正交 TMX。地图使用 16×16 格子、`Back` 层和内联图块集。`Back` 与 `Buildings` 层使用 CSV。图块图片在 TMX 中引用 `tiles.png`。地图最大 64×64 格。

## 运行时扩展

| 模块 | 首版范围 | 附加输入或依赖 | 本模块负责写入 |
|---|---|---|---|
| `enemy` | 指定原版地图刷一只紫色史莱姆变体。 | Farm Type Manager 1.23.0 或以上。 | FTM 附属包的生成区域与怪物参数。使用原版地图和史莱姆行动。 |
| `dungeon` | 用户地图、史莱姆、一次击败奖励，以及入口和返回。 | TMX、图块、Farm Type Manager 1.23.0 和 BETAS 3.3.4 或以上。 | `Data/Locations`、地图资源、双向传送、FTM 刷怪附属包和 `Data/TriggerActions` 的击败奖励。 |
| `skill` | 原版技能经验来源和一次等级奖励。 | BETAS 3.3.4 或以上。 | `Data/TriggerActions` 的经验与奖励触发。技能限原版技能。 |
| `automation` | 相邻箱子与小桶之间的加工流程。 | Automate 2.2.4 或以上。 | `Data/Machines` 的小桶加工规则。相邻箱子的搬运由 Automate 提供。 |
| `interface` | 键盘或手柄开关 HUD 信息。 | 本仓库运行时 DLL。 | SMAPI 附属包的 DLL、清单和 HUD 模式配置。 |
| `balance` | 单人时钟推进倍率。 | 本仓库运行时 DLL。 | SMAPI 附属包的 DLL、清单和时钟模式配置。与 `interface` 使用相同的附属包 ID 后缀。 |
| `minigame` | 单幕双选题、正确奖励和返回游戏。 | Content Patcher。 | `Data/Events/BusStop` 中的双选事件及其奖励分支。 |

先验证敌人的生成、攻击、击败和掉落。地牢额外验证返回路径与重复击败。成长模块验证升级前后与读档。自动化模块测试箱子满载、原料不足和重复加工。界面模块测试开关、窗口切换和返回标题。时钟模块对比游戏时间和实际耗时，并检查菜单与剧情暂停。小游戏分别测试两种答案。

界面和时钟需要先用本地游戏安装编译共享运行时项目。需要 .NET 6 SDK 或有 .NET 6 目标包的 SDK。用 `--asset 'runtime=运行时DLL路径'` 将产物提供给生成命令。

```powershell
$GameDir = 'C:\路径\Stardew Valley'
dotnet build .\runtime\ModFactoryRuntime.csproj -c Release "-p:GamePath=$GameDir"
$RuntimeDll = '.\runtime\bin\Release\net6.0\ModFactoryRuntime.dll'
uv --no-cache run python -X utf8 -m mod_factory create --module interface --mod-id Demo.HudNote --request '用 F8 开关今日目标面板。内容为收集木材。' --asset "runtime=$RuntimeDll"
```

框架依赖的文档说明了自动化、刷怪、运行时触发与 SMAPI 接入。时钟模块使用和 TimeSpeed 相同的游戏时间字段。 [Farm Type Manager](https://github.com/Esca-MMC/FarmTypeManager#content-packs) · [BETAS 触发](https://stardew.button.gay/docs/betas/triggers) · [Automate](https://github.com/Pathoschild/StardewMods/blob/stable/Automate/docs/README.md) · [SMAPI](https://github.com/Pathoschild/SMAPI) · [TimeSpeed 源码](https://github.com/cantorsdust/StardewMods/blob/master/TimeSpeed/Framework/TimeHelper.cs)

## 图片描述

可以单独生成和编辑图片描述。程序只写 JSON。生成模组时可用 `--image-description` 关联该文件，图片仍通过现有素材参数导入。

```powershell
uv --no-cache run python -X utf8 -m mod_factory describe-image --request '四条腿的紫色鱼，侧视，16×16，透明背景。' --output .\runs\image-descriptions
```
