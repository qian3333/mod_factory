# 星露工坊 · Stardew Mod Factory

这是一个非官方模组工作台。默认在本机运行。也可试用独立的[单机多账户工作台](docs/HOSTED.md)。原创代码、提示词和随附示例素材使用 Apache-2.0。Wiki 正文与外部框架各自采用上游许可。[许可证](LICENSE) · [素材及第三方来源](THIRD_PARTY_NOTICES.md)

首次试玩可以从六个用例开始。每例附有需求、所需素材和游戏内验收步骤。 [由简到繁的六个试玩用例](examples/playtests/README.md)

从自然语言需求生成星露谷物语模组。项目包含 34 个首版内容模块。按模块查看生成范围、素材、依赖和游戏内验收项。 [模块清单](docs/MODULES.md) · [待办](TODO.md)

在工作台和 `project` 命令中，模型先阅读世界概述、可用模块的能力范围和候选 Skill 简介，逐项拆解需求并选择 Skill。启用本地 Wiki 时，程序按目标检索资料，模型结合所选 Skill 正文复核候选摘录。规划阶段只使用已采纳的引文。没有可靠引文时，明确的需求仍可按 Skill 和模块约束规划。影响玩法的歧义会触发追问。 [世界概述](context/stardew-valley.md) · [知识库与复核记录](docs/WIKI_KNOWLEDGE.md)

遇到多人关系或较多目标时，模型先分配角色、物品、素材和依赖，再按依赖顺序填写各任务。工作台显示当前任务和进度。单项出错时，程序只请求修正该任务，再检查整份方案。[分阶段规划与恢复](docs/PROJECT_WORKFLOW.md#分阶段规划与恢复)

方案通过检查且素材齐全后，工作台在本地编译补丁并校验 ZIP。项目命令默认也在本地编译。为兼容旧版 CLI，运行 `project new` 或 `project resume` 时，如果同时在命令行指定 `--base-url` 和 `--model`，程序会额外调用模型编写物品、制作配方和换肤补丁。加上 `--local-compile` 可避免这部分调用。单模块命令 `create` 和 `revise` 仍会请模型为这三类内容编写补丁。

## 打开本地工作台

使用 Python 3.11 或更高版本。从下载的源码目录安装一次。安装后可从任意目录启动。

```powershell
uv tool install .
mod-factory workbench --open
```

要直接试用当前源码，在仓库根目录运行以下命令。

```powershell
uv --no-cache run --no-project --offline python -B -X utf8 -m mod_factory workbench --open
```

浏览器会打开 `http://127.0.0.1:8765/`。点击「运行离线示例」可直接生成骷髅与蝙蝠地牢。该示例使用固定方案和随附素材。制作自己的项目时，请打开「模型设置」，填写服务地址、模型名和所需的 API Key。点击「测试连接」会发送一次小型模型请求。测试不会修改配置。点击「保存配置」才会将设置写入本机。

1. 输入玩法想法，或点击一张玩法示例卡。切换示例会新建草稿。工作台将之前的输入和素材引用保存在当前浏览器。
2. 点击「上传素材」或「素材库」。上传文件通过检查后就会进入本机素材库。需要示例文件时，点击「使用示例素材」。多个角色可使用 `alan_sprite`、`chao_sprite` 等不同的别名。
3. 按 Enter 或点击「发送」。工作台会在本地回复问候。需求不完整时，工作台会追问影响玩法的细节。需求判断和方案规划可能调用模型并产生费用。
4. 查看方案中的制作任务、价格、时间、地点和缺失素材。点击「对照原话与方案字段」可查看完整字段。需要修改时，点击「修改需求并重新规划」。新需求通过判断后，工作台保留已有素材并重新规划。
5. 点击「确认并开始制作」。如果关闭「预览方案」，工作台会自动制作不超过两项任务且没有未覆盖目标的方案。其他方案仍需确认。
6. 工作台优先使用你上传的素材。默认关闭「AI 补图」。缺图时，先选择已有素材或上传新图。也可勾选要单独补画的图片。开启自动补图后，工作台只会为缺少匹配素材的定尺寸 PNG 调用模型。TMX、未定尺寸的图块、音频和运行时文件需要自行提供。
7. 在「我的项目」查看进度、收藏或归档项目。暂停会等当前任务结束。恢复时，工作台复用已通过检查的任务。下载 ZIP 后，请在游戏中试玩。替换素材触发重新制作时，仍可下载上次成品。
8. 在已打包项目的「继续修改」中输入“只把四条腿鱼的买价改成 200 金”。工作台会调用模型追问缺少的信息或给出差异。核对买价、出货价和需要重做的任务。点击「确认并生成新版」后，程序按预览重新编译受影响的任务，无需再次调用模型。
9. 在「版本记录」中选择两个版本，点击「比较版本」。可单独下载旧版。恢复 V1 会保留 V2，并将 V1 的成品和对应试玩记录作为 V3。恢复无需调用模型。恢复前请确认是否放弃尚未发布的修改。

成品对话可以同时修改已有任务的多个设置。当前保留任务分工、素材绑定和项目内的对象引用。替换图片请用「项目素材」。需要新增任务或调整模块关系时，请新建项目。每次修订后，在「本版建议复测」核对需要重新试玩的行为。[修订限制和恢复方法](docs/WORKBENCH.md#修改和恢复成品)

在「模型设置」中调整新项目的用量上限。默认每个项目最多调用模型 60 次、补图 8 张，已报告的 Token 达到 500,000 后暂停下一次调用。未知用量会单独显示。可选填每百万输入和输出 Token 的单价。费用估算只覆盖有输入和输出明细的请求。已有项目请在「用量设置」中调整。

判断阶段只接收本轮文字和之前的玩法问答。工作台把试图更改系统规则的消息留在草稿中，提示玩家重述玩法。角色台词可以放在引号内。已经发送的对话、待重试的文字和素材保存在项目目录的 `.intake/`。关闭浏览器后，从首页「继续草稿」恢复。[判断模块](mod_factory/intake.py) · [判断提示词](prompts/intake.md)

新项目保存在 `runs/workbench/`。素材库位于 `runs/.library/`。用 `--projects 目录` 指定其他项目目录，或用 `--port 端口` 更换监听端口。未发送的草稿按浏览器、端口和工作区保存。清除网站数据会移除这些草稿。CLI 可以读写同一个项目。处于「待确认方案」阶段的项目须先在工作台确认。[工作台接口、浏览器测试与部署边界](docs/WORKBENCH.md)

安装版在 Windows 使用 `%LOCALAPPDATA%\ModFactory` 工作区。macOS 使用 `~/Library/Application Support/ModFactory/`。Linux 使用 `$XDG_DATA_HOME/ModFactory/`，缺省为 `~/.local/share/ModFactory/`。配置、项目和 Wiki 缓存分别保存在工作区的 `config.json`、`runs/` 和 `.wiki-cache/`。在「我的项目」可打开实际目录。

从已有配置、项目或缓存的源码目录启动时，程序继续使用该目录。安装版也可以打开原工作区。用 `--workspace` 指向包含 `config.json` 或 `runs` 的目录。也可以设置 `MOD_FACTORY_WORKSPACE`。以下命令中的路径需换成你的工作区。

```powershell
mod-factory --workspace "D:\ModProjects" workbench --open
mod-factory --workspace "D:\ModProjects" demo
```

## 试用多账户模式

安装后，在终端创建一个测试账户。保存终端显示的一次性输出，然后启动托管服务。

```powershell
mod-factory hosted account alice
mod-factory hosted serve
```

打开 <http://127.0.0.1:8766/>，使用访问码登录。未配置托管模型时，可直接运行离线地牢示例。个人模型配置与托管服务分开。托管模式支持其中 32 个模块，另有两个模块需要在本地提供 DLL。当前只适合单机试用。[管理访问码、模型、配额与备份](docs/HOSTED.md)

## 准备

- 使用 Python 3.11 或更新版本。程序只使用标准库。以下命令通过 `uv` 启动 Python。如果终端能调用 `python`，可直接使用它。
- 准备一个支持 `/chat/completions` 的文本模型。Base URL 使用模型服务提供的 API 路径，例如以 `/v1` 结尾。
- 本项目生成的内容包声明最低版本为 SMAPI 4.4.0 和 Content Patcher 2.9.0。SMAPI 4.4.0 需要 Windows 版星露谷物语 1.6.14 或更高版本。安装其他版本时，请同时满足该版本及所用框架的游戏版本要求。 [SMAPI 4.4.0 发布说明](https://github.com/Pathoschild/SMAPI/releases/tag/4.4.0) · [Content Patcher 作者安装指南](https://github.com/Pathoschild/StardewMods/blob/stable/ContentPatcher/docs/README.md#install)

需要手动配置时，在工作区的 `config.json` 中填写服务地址、API Key 和模型名。

```json
{
  "url": "https://<服务地址>/v1",
  "apikey": "<你的 API Key>",
  "model": "<模型名称>"
}
```

打开 PowerShell。进入项目根目录并测试连接。

```powershell
uv --no-cache run python -X utf8 -m mod_factory probe
```

`config.json` 以明文保存在本机，Git 会忽略此文件。工作台按完整服务地址保存 Key。在环境变量中同时设置 `MOD_FACTORY_BASE_URL` 和 `MOD_FACTORY_API_KEY`。工作台会忽略没有绑定地址的环境密钥。只有命令行未配置本地地址时，才可用显式的 `--base-url` 绑定单次调用的环境密钥。删除本机保存的密钥不会清除环境变量。设置页显示当前生效的来源。

模型服务会收到需求和生成上下文。运行记录保存提示词、输入和模型回复。分享成品时，只分发项目的发布 ZIP。

## 本地 Wiki 知识库

个人使用时，可主动同步英文 Modding 文档。同步和检索均可在配置模型前执行。只用 Skill 时，运行 `mod-factory --knowledge skills-only workbench --open`。该模式跳过 Wiki 检索，也会阻止带旧 Wiki 引文的任务重新提交给模型。CLI 可使用同一选项或设置 `MOD_FACTORY_KNOWLEDGE=skills-only`。Wiki 正文的非商业条件和随附素材授权见[许可与来源](THIRD_PARTY_NOTICES.md)。

```powershell
uv --no-cache run --offline python -X utf8 -m mod_factory wiki sync
uv --no-cache run --offline python -X utf8 -m mod_factory wiki status
uv --no-cache run --offline python -X utf8 -m mod_factory wiki search "双胞胎 NPC 的周一和雨天日程，最爱紫水晶" --module npc
```

第一次同步需要联网下载文档。`uv --offline` 只约束 Python 环境解析。索引建好后，`create`、`revise` 和 `project new` 会自动查询本地正文。检索结果含章节、原文、修订号和来源链接。 [版本、更新方式与运行记录](docs/WIKI_KNOWLEDGE.md)

## 在同一项目中调度多个模块

在仓库根目录打开 PowerShell。下例读取组合用例的原始需求，使用已配置的文本模型规划任务，并导入现有图标。首次运行使用一个新目录。

```powershell
$Project = '.\runs\carving-project'
$Case = Get-Content -Raw -Encoding UTF8 '.\examples\playtests\project-item-recipe.json' | ConvertFrom-Json
uv --no-cache run --offline python -X utf8 -m mod_factory project new --project $Project --mod-id Demo.Carving --request $Case.input.request --asset 'icon=.\examples\playtests\assets\four-legged-fish.png'
uv --no-cache run --offline python -X utf8 -m mod_factory project status --project $Project
uv --no-cache run --offline python -X utf8 -m mod_factory project status --project $Project --settings
```

模型读取世界概述和全部模块的职责。程序先检查需求归属、依赖类型、写入条目、文件冲突和依赖环。每个任务在独立进程中运行。配方可通过 `output_id: {"from":"物品任务ID"}` 引用同包的新物品。查看单个模块的声明可运行 `python -m mod_factory modules --module recipe`。

自动规划先从玩家原话提取玩法要求，再逐项检查任务方案。对于事件和节庆，程序会检查好感门槛、地点、是否只演一次、谁出场、谁开口，以及指定台词。对于村民日程，程序按日期、天气和好感选择当天的路线，再检查站点和出发或到达时刻。程序也会检查玩家明确禁止的改动。运行 `project status`，按 `gameplay_conditions.record` 找到原话、预期、方案值和每次修复的记录。状态 `partial` 表示仍有要求需要另行确认。[玩法条件检查](docs/PROJECT_WORKFLOW.md#玩法条件怎样影响派工)

想知道“这个值是谁定的”，运行最后一条命令。它列出物品、鱼种和商店的买卖与获取设定，以及 NPC 的初见台词、住所和日程。玩家只指定出货价为 65 金时，出货价旁会显示原话。模型另选的商店和玩家买价则各有一行“模型补全”。项目接受分工后即可查看，缺素材时也能查看。[如何读设定来源](docs/PROJECT_WORKFLOW.md#怎样查看设定来源)

要生成既能在海滩钓到、又能在威利店里买到的四条腿鱼，用 `fish` 创建鱼种，用 `shop` 引用该鱼。示例提供同一份需求的模型入口和离线复现命令。[四条腿鱼组合用例](examples/playtests/README.md#四条腿鱼既能买又能钓)

| 项目状态或提示 | 怎样继续 |
|---|---|
| 缺素材 | 按状态中的别名执行 `python -m mod_factory project asset --project $Project --asset 'icon=本地图标路径'`，然后执行 `project resume`。 |
| 规划器提出问题 | 执行 `python -m mod_factory project answer --project $Project --text '你的回答'`，再执行 `project resume`。 |
| 某任务失败或中断 | 修复状态中指出的问题。用实际任务 ID 执行 `python -m mod_factory project resume --project $Project --retry 任务ID`。单纯运行 `resume` 会保留耗尽的尝试。 |
| 模型配置或服务故障 | 工作台暂停该项目的模型任务和补图。服务恢复且退避时间结束后，执行 `python -m mod_factory project resume --project $Project --retry '@service'`。需要继续补图时，请在工作台点击「恢复模型服务」。 |
| 需要更换未发布项目的分工 | 在工作台点击「修改需求并重新规划」，或执行 `python -m mod_factory project resume --project $Project --retry '@plan'`。程序将原分工存入 `history`，保留素材和旧尝试目录，重新调用规划模型。 |
| 已构建 | 从 `release.zip` 字段找到 ZIP。从项目目录打开该相对路径。游戏验收状态初始为 `pending`。 |

完整的继续命令为 `python -m mod_factory project resume --project $Project`。若使用 uv，在命令前加 `uv --no-cache run --offline`。`--offline` 仅约束 uv，模型阶段仍连接配置的服务。服务请求超时由 `--timeout` 控制。每个任务尝试的总时限由 `--task-timeout` 控制，默认 600 秒。

`project.json` 保存分工、素材绑定、每次尝试和阻塞原因。`attempts` 保存检查过的产物和模型调用。`releases` 保存通过静态检查的组合包。可用 `--plan 本地方案.json` 导入自己的分工，派工检查与模型方案相同。修改已确定的玩法分工时创建新项目。当前项目按文件和具体补丁条目检查冲突，遇到重叠写入会报告双方任务。[模块职责](docs/MODULES.md) · [调度与故障验收](docs/PROJECT_WORKFLOW.md)

## 生成和修改模组

`create` 默认使用 `item`。一个模组可以包含多件物品。物品可上架到皮埃尔的杂货店、星之果实餐吧、玛妮的牧场或威利的鱼店。也可以只注册物品，供后续配方或任务引用。

验收时，提前准备 16×16 非交错 PNG。下列命令以当前目录中的 PNG 为例。文本模型生成方案和补丁，程序把传入的图片打进模组包。

```powershell
uv --no-cache run python -X utf8 -m mod_factory create --mod-id Demo.MoonCandy --request-file .\examples\moon-candy.txt --icon .\moon-candy.png
```

仓库内已准备好「四条腿鱼」的需求和 PNG。下面的命令将它加到威利的鱼店，并约束购买价为 100 金。

```powershell
uv --no-cache run python -X utf8 -m mod_factory create --mod-id Demo.FourLeggedFish --request-file .\examples\four-legged-fish.txt --icon .\examples\four-legged-fish.png --require shop_price=100
```

### 怎样核对生成结果

项目详情列出已解析的对象引用、待确认的设定、模型调用和发布检查。模型调用记录只显示服务来源，不显示服务路径、认证头或提示词。部分服务不返回 Token 用量，此时页面显示「未知」。展开设定来源核对玩家原话和默认值。新发布包的 `archive_audit` 记录按任务统计的独立检查次数。静态检查通过后仍需试玩。

从源码目录运行以下命令可比较不同模型。首次使用新目录。`--live` 会向配置的服务提交三个项目，可能产生费用。模型服务失败时测试停止。省略该参数只读取已生成的结果。

```powershell
uv --no-cache run --offline --no-project python -B -X utf8 tests/model_regression.py runs/model-a --live
uv --no-cache run --offline --no-project python -B -X utf8 tests/model_regression.py runs/model-a
```

这三个用例核对鱼店与钓获物的关联、两个同价商品和骷髅的刷怪设置。测试使用 `skills-only` 和已有图标。测试结果保存在 `regression.json`。换模型时可加 `--model 模型名`，并指定其他新目录。

### 多物品与价格约束

运行三物品示例。月露糖和金萤果分店上架。银叶仅注册。每件物品使用自己的 ID 和图标。商品购买价与玩家卖出价分别保存。 [物品数据](https://stardewvalleywiki.com/Modding:Objects) · [商店数据](https://stardewvalleywiki.com/Modding:Shops)

```powershell
uv --no-cache run python -X utf8 -m mod_factory create --mod-id Demo.MoonShop --request-file .\examples\moon-shop-pack.txt --item-icon 'moon_candy=.\moon-candy.png' --item-icon 'golden_fruit=.\golden-fruit.png' --item-icon 'silver_leaf=.\silver-leaf.png' --require moon_candy.shop_price=180 --require golden_fruit.shop_price=240
```

重复使用 `--item-icon`，给每件物品导入一张 PNG。命令中的键与 `plan.json` 内 `item.entries` 的键一致。

模型从原文提取明确的固定价格，并记录对应的物品和引用。程序检查方案是否符合拆解出的价格。用 `--require shop_price=180` 给单件设置硬约束。多件使用 `--require 物品键.字段=值`。可选字段为 `shop_price` 和 `sell_price`。同一物品的同一字段优先使用显式约束。

程序打印运行目录及 ZIP 路径。`intent.json` 保存目标、约束、价格和 Skill 入选理由。`plan.json` 保存设计方案。`calls` 保存每次调用的提示词、Skill、模型输出和检查结果。`trace.jsonl` 保存各阶段的状态。`report.json` 保存构建结果、各阶段加载的 Skill 和产物哈希值。

单模块 `create` 和 `revise` 也会打印 `setting-sources.json` 的路径，供你查看上述字段。修订时可以看到哪些值沿用前版。用 `--require` 指定的价格会显示对应命令参数。

用 `--module skin` 生成金枪鱼换肤。导入的皮肤图标须为 16×16、8 位 RGB 或 RGBA 非交错 PNG。程序只接受一个 `EditImage` 补丁，坐标必须落在金枪鱼的贴图区域。 [Content Patcher 贴图示例](https://github.com/Pathoschild/StardewMods/blob/stable/ContentPatcher/docs/author-guide.md#actions)

```powershell
uv --no-cache run python -X utf8 -m mod_factory create --module skin --mod-id Demo.TunaSkin --request-file .\examples\tuna-skin.txt --icon .\tuna.png
```

用 `--module recipe` 新增一条制作菜单配方。材料和产物从模块提供的原版物品表选择。解锁可用默认规则或技能等级。产物使用原版图标，运行时省略图片参数。示例消耗 5 个木材和 2 个树液，产出 2 个原版火把。 [支持的物品表](mod_factory/modules/recipe.py) · [配方数据文档](https://stardewvalleywiki.com/Modding:Recipe_data)

```powershell
uv --no-cache run python -X utf8 -m mod_factory create --module recipe --mod-id Demo.ResinTorch --request-file .\examples\resin-torch-recipe.txt
```

把 `$ModRun` 设为 `create` 输出的运行目录。运行下面的命令，只修改商店购买价。程序会保留原运行和原图标。新运行的 `changes.diff` 显示 JSON 差异。

```powershell
$ModRun = '.\runs\run-替换为实际目录'
uv --no-cache run python -X utf8 -m mod_factory revise --from-run $ModRun --allow shop_price --request-file .\examples\revise-price.txt
```

多件模组还要用 `--entry` 选择目标物品。下面的命令只修改月露糖的购买价。程序保留所有物品 ID 和图标。

```powershell
uv --no-cache run python -X utf8 -m mod_factory revise --from-run $ModRun --entry moon_candy --allow shop_price --request-file .\examples\revise-price.txt
```

## 把生成的 ZIP 装进游戏

拿到成品后，可以直接在游戏电脑上安装。以下目录名取自试玩用例。

1. 安装与游戏版本兼容的 SMAPI。Windows 用户运行安装包里的 `install on Windows.bat`。 [Windows 安装指南](https://stardewvalleywiki.com/Modding:Installing_SMAPI_on_Windows)
2. 将 Content Patcher 解压到游戏目录的 `Mods` 文件夹。四条腿鱼、巡夜火把和阿澜使用这个框架。 [Content Patcher 作者安装指南](https://github.com/Pathoschild/StardewMods/blob/stable/ContentPatcher/docs/README.md#install)
3. 解压要试玩的成品 ZIP，把里面的模组文件夹放入 `Mods`。例如，鱼包安装后的文件路径是 `Mods/[CP] Playtest.FourLegFish/manifest.json`。同级还有 `content.json` 和 `assets`。 [SMAPI 玩家安装指南](https://stardewvalleywiki.com/Modding:Player_Guide/Getting_Started#Install_mods)
4. 安装潮痕试炼时，额外安装 Farm Type Manager 1.23.0 或更高版本、BETAS 3.3.4 或更高版本。将地牢 ZIP 中的 `[CP] Playtest.TideTrial` 和 `[FTM] Playtest.TideTrial` 两个目录都放入 `Mods`。前者提供地图与奖励，后者提供刷怪配置。 [FTM 内容包文档](https://github.com/Esca-MMC/FarmTypeManager#content-packs) · [BETAS 击杀触发文档](https://stardew.button.gay/docs/betas/triggers#monsterkilled)
5. 在游戏目录运行 `StardewModdingAPI.exe`，打开测试存档。查看 SMAPI 启动日志，确认所需框架和内容包已加载。地牢应能看到两个内容包分别由 Content Patcher 和 Farm Type Manager 加载。

以四条腿鱼为例，在 SMAPI 控制台逐行输入以下命令。检查第一条命令列出的补丁状态。在两份导出文件里搜索 `Playtest.FourLegFish_Item`，核对物品基础售价 40、威利鱼店购买价 100。最后到威利的柜台实际买一条，检查钱包和背包。 [Content Patcher 调试命令](https://github.com/Pathoschild/StardewMods/blob/stable/ContentPatcher/docs/author-guide/troubleshooting.md#patch-commands)

```text
patch summary Playtest.FourLegFish
patch export Data/Objects
patch export Data/Shops
```

作者提供了适用于 `manifest.json` 和 Content Patcher `content.json` 的 JSON Schema。可用这些规则检查文件结构。FTM 的 `content.json` 使用 FTM 自己的格式。游戏内效果需要通过 SMAPI 加载、数据导出和试玩确认。 [SMAPI 校验规则](https://github.com/Pathoschild/SMAPI/blob/develop/docs/technical/web.md#using-a-schema-file-directly) · [Content Patcher 作者对验证范围的说明](https://github.com/Pathoschild/StardewMods/blob/stable/ContentPatcher/docs/author-guide/troubleshooting.md#schema-validator)

## 游戏内验收

### 工作台和多模块项目

将 `$Project` 设为含 `project.json` 的目录。准备好游戏、Content Patcher 和项目所需的依赖。每个附加依赖用一个 `--dependency-dir` 指定。以下示例使用只依赖 Content Patcher 的项目。

```powershell
$GameDir = 'C:\路径\Stardew Valley'
$ContentPatcherDir = Join-Path $GameDir 'Mods\ContentPatcher'
uv --no-cache run --no-project --offline python -B -X utf8 -m mod_factory launch --run $Project --game-dir $GameDir --content-patcher-dir $ContentPatcherDir
```

1. 记下命令打印的试玩目录。只想准备文件时，加 `--prepare-only`。
2. 在测试存档中执行打印的 `patch export` 命令。打开试玩目录中的 `session.json`。按 `export_files` 的映射，把游戏导出文件放入同目录的 `exports`。
3. 将 `$Session` 设为试玩目录。先运行下列命令核对导出数据。完成实际试玩后，另加 `--play passed` 或 `--play failed` 记录人工结果。

```powershell
uv --no-cache run --no-project --offline python -B -X utf8 -m mod_factory record-game --run $Project --session $Session
```

程序按发布包摘要识别版本。导出数据不符时，人工通过也不能覆盖失败结果。没有导出检查的任务会标记为 `manual_only`。这些任务需要人工验证。旧版项目缺少归档检查时，请先执行 `project resume`。

### 单模块运行目录

给 `launch` 提供产物目录、游戏目录和已有的 Content Patcher 安装目录。程序通过 `SMAPI_MODS_PATH` 使用独立的模组目录。启动后请选择测试存档。SMAPI 的模组目录和存档目录是独立设置。 [SMAPI 模组目录文档](https://stardewvalleywiki.com/Modding:Player_Guide/Getting_Started#Can_I_have_different_mod_groups?)

```powershell
$GameDir = 'C:\路径\Stardew Valley'
$ContentPatcherDir = Join-Path $GameDir 'Mods\ContentPatcher'
uv --no-cache run python -X utf8 -m mod_factory launch --run $ModRun --game-dir $GameDir --content-patcher-dir $ContentPatcherDir
```

### 物品模块

1. 打开测试存档。用终端打印的 `patch summary` 命令检查补丁。
2. 在控制台运行 `patch export Data/Objects` 和 `patch export Data/Shops`。记下控制台打印的导出路径。
3. 到各目标商店检查图标和价格。购买本次上架的物品。检查背包中的物品。
4. 退出游戏。把这次导出的两个文件和购买结果传给 `record-game`。 [Content Patcher 调试指南](https://github.com/Pathoschild/StardewMods/blob/stable/ContentPatcher/docs/author-guide/troubleshooting.md)

```powershell
$ObjectsExport = 'C:\路径\替换为本次物品数据导出文件.json'
$ShopsExport = 'C:\路径\替换为本次商店数据导出文件.json'
uv --no-cache run python -X utf8 -m mod_factory record-game --run $ModRun --objects $ObjectsExport --shops $ShopsExport --purchase passed
```

购买失败用 `--purchase failed`。尚未购买时省略该参数。仅注册的物品通过导出数据检查。

### 皮肤模块

1. 启动皮肤模组的运行目录。打开测试存档。运行终端打印的 `patch summary` 命令。
2. 在控制台运行 `patch export Maps/springobjects`。记下导出的 PNG 路径。
3. 在游戏里查看金枪鱼的物品图标。退出游戏后，提交导出的 PNG 和人工外观结果。

```powershell
$TextureExport = 'C:\路径\替换为本次导出的贴图.png'
uv --no-cache run python -X utf8 -m mod_factory record-game --run $ModRun --texture $TextureExport --appearance passed
```

程序比较导出贴图中目标区域的像素和包内 PNG。人工外观未验收时，省略 `--appearance`。`game-tests` 子目录保存游戏验收报告及导出数据副本。构建报告记录静态检查。

### 制作配方模块

1. 用配方运行目录启动游戏。打开测试存档。走到符合解锁条件的游戏日或技能等级。默认配方在一天开始时学习。技能配方在对应的升级界面学习。 [配方解锁条件](https://stardewvalleywiki.com/Modding:Recipe_data#Unlock_conditions)
2. 先用不足的材料检查制作被阻止。备齐材料后制作一次。检查扣除数量和产物数量。
3. 在 SMAPI 控制台运行 `patch export Data/CraftingRecipes`。记下导出路径。退出游戏后提交导出文件和制作结果。

```powershell
$RecipesExport = 'C:\路径\替换为本次配方数据导出文件.json'
uv --no-cache run python -X utf8 -m mod_factory record-game --run $ModRun --recipes $RecipesExport --craft passed
```

## 开发检查

```powershell
uv --no-cache run --no-project --offline python -X utf8 -m unittest discover -s tests -v
uv build --out-dir dist
uv --no-cache run --no-project --offline python -X utf8 tests/smoke_release.py dist
```

测试使用模拟模型响应，覆盖价格约束、多物品 PNG 导入、单物品修改、旧运行兼容、皮肤像素和制作配方。设置 `MOD_FACTORY_TEST_LOOPBACK=1` 可改用本机 HTTP 模拟服务。真实模型和游戏仍需独立验收。

发行测试从 wheel 安装到临时环境。在源码目录外启动网页、读取已提交的草稿并验证离线地牢 ZIP。构建只选取声明的源码、文档与资源。模型凭据、个人项目和 Wiki 缓存留在工作区。

`mod_factory/modules` 注册内容模块。每个模块提供方案字段、提示词和技能、补丁检查规则及游戏验收方式。`mod_factory/runner.py` 负责共用的模型调用、修复、打包和运行记录。旧运行报告默认走 `item`。商店技能参考了社区 Wiki 和公开模组。 [物品文档](https://stardewvalleywiki.com/Modding:Objects) · [商店示例](https://stardewvalleywiki.com/Modding:Shops#Examples) · [Pets Enhanced Mod 内容包](https://github.com/SunkenLace/PetsEnhancedMod/blob/main/Pets%20Enhanced%20Mod/%5BContent%20Patcher%5D%20Pets%20Enhanced%20Assets/content.json)

添加已有模块可用的 Skill 时，在 `skills/<id>/SKILL.md` 写入 `name` 和单行 `description`，再在模块的 `SKILL_CANDIDATES` 注册 ID。项目拆解时，模型根据简介和模块范围选择 Skill。请在简介中写明适用场景。Wiki 复核时，程序加载当批目标选中的 Skill 正文。项目规划时，程序加载所选 Skill 和相应模块的 `CORE_SKILLS`。单模块入口在拆解时就加载该模块的候选正文。
