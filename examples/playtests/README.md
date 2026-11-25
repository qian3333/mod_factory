# 星露谷模组试玩用例

这六例按玩家需要验证的环节排序。每例有一份可编辑的中文需求。上传的素材都在本目录。用例 5 和 6 共用同一间石室，可逐步验证地图和战斗。

| 编号 | 模块 | 需求原文 | 随附素材 |
|---|---|---|---|
| 1 | `item` | [威利的四条腿鱼](requests/01-shop.txt) | [16×16 鱼图标](assets/four-legged-fish.png) |
| 2 | `recipe` | [巡夜火把](requests/02-recipe.txt) | 复用原版木材、树液和火把，无需上传文件 |
| 3 | `npc` | [制图师阿澜](requests/03-npc.txt) | [64×128 行走图](assets/alan-walk.png) · [64×64 立绘](assets/alan-portrait.png) |
| 4 | `quest` | [修补潮位尺](requests/04-quest.txt) | 需求中附任务目标和致谢原文，游戏内使用原版石头 |
| 5 | `map` | [潮痕石室](requests/05-map.txt) | [12×9 格 TMX 地图](assets/tide-room.tmx) · [128×16 图块集](assets/tiles.png) |
| 6 | `dungeon` | [潮痕试炼](requests/06-dungeon.txt) | 复用第 5 例的地图与图块，史莱姆使用原版精灵 |

## 运行一个用例

在本仓库根目录打开 PowerShell。第一条命令离线检查全部输入。第二条调用 `config.json` 中配置的文本模型，只生成第 1 例。把编号换为 2 至 6 即可运行其他用例。

```powershell
uv --no-cache run --offline python -X utf8 -m examples.playtests.run
uv --no-cache run --offline python -X utf8 -m examples.playtests.run 1 --create
```

生成后，把终端打印的实际运行目录填入 `$ModRun`。下面的命令离线检查该运行的方案、ZIP 摘要和打包素材。`--offline` 限制 uv 下载依赖。带 `--create` 的命令仍会访问已配置的模型服务。

```powershell
$ModRun = '.\runs\playtests\01-shop\run-替换为实际目录'
uv --no-cache run --offline python -X utf8 -m examples.playtests.run 1 --check-run $ModRun
```

[判定字段](cases.json)只用于离线检查。模型接收需求原文，测试脚本不传入预期答案。若模型误把两个价格对调，产物核对会指出字段和预期值。若要研究模型如何做出决定，可查看该运行的 `intent.json` 和 `plan.json`。

## 在游戏中验收

使用测试存档。各用例单独启动。用例 5 和 6 占用镇上的同一入口，同时安装会干扰定位。成品声明的最低版本为 SMAPI 4.4.0 和 Content Patcher 2.9.0。SMAPI 4.4.0 需要 Windows 版星露谷物语 1.6.14 或更高版本。可以按下方命令启动独立测试目录，也可以直接安装成品 ZIP。 [手动安装步骤](../../README.md#把生成的-zip-装进游戏) · [SMAPI 版本要求](https://github.com/Pathoschild/SMAPI/releases/tag/4.4.0)

```powershell
$GameDir = 'C:\实际安装路径\Stardew Valley'
$Patcher = Join-Path $GameDir 'Mods\ContentPatcher'
uv --no-cache run --offline python -X utf8 -m mod_factory launch --run $ModRun --game-dir $GameDir --content-patcher-dir $Patcher
```

第 6 例另需 Farm Type Manager 1.23.0 或更高版本，以及 BETAS 3.3.4 或更高版本。把下面的路径换成各框架实际包含 `manifest.json` 的目录。启动器会将依赖放进本次独立的 Mods 目录。 [Farm Type Manager](https://github.com/Esca-MMC/FarmTypeManager) · [BETAS](https://github.com/Spiderbuttons/BETAS)

```powershell
$Ftm = Join-Path $GameDir 'Mods\FarmTypeManager'
$Betas = Join-Path $GameDir 'Mods\BETAS'
uv --no-cache run --offline python -X utf8 -m mod_factory launch --run $ModRun --game-dir $GameDir --content-patcher-dir $Patcher --dependency-dir $Ftm --dependency-dir $Betas
```

### 1．商店能区分买价、卖价吗？

- **准备**　使用利润率 100% 的存档，在威利营业时到鱼店，留一个空背包格。
- **通过条件**　商店显示「四条腿鱼」和紫色四腿图标。买一条，钱包减少 100 金，背包增加一条。只把这条鱼放进出货箱，过夜结算应为 40 金。
- **反例**　用余额 99 金的存档尝试购买。钱包和背包数量都应保持原值。本例使用 `item`，钓获条件由另一个 `fish` 模块负责。

### 2．配方能精确扣除两种材料吗？

- **准备**　用新角色打开制作菜单。清空火把，准备 4 木材和 2 树液，附近不放可供制作的箱子。
- **反例**　选择「巡夜火把」。此时缺 1 树液，应无法制作。确认选择的是新增配方。
- **通过条件**　补足第 3 个树液，制作一次。木材和树液都应归零，背包新增 2 个火把。原版火把配方仍有独立条目。

### 3．角色、行走图和立绘指向同一个人吗？

- **准备**　在普通日第一次前往公交站。到坐标 `(4,5)` 附近找戴蓝绿帽、系黄围巾的阿澜。
- **通过条件**　地图人物完整，脚下没有相邻帧的像素。第一次交谈时显示本包提供的立绘，对白逐字为「等雾散了，我带你认潮线。」在角色数据里核对生日为夏季 17 日。
- **重载检查**　过夜存档，再退回标题读档。公交站仍只有一位阿澜。首版角色驻留在公交站，本例只验驻点日程。精灵表每帧 16×32，普通对白使用第一个 64×64 立绘格。 [NPC 素材规格](https://stardewvalleywiki.com/Modding:NPC_data)

### 4．任务能跨日投递、交付并只付一次钱吗？

- **准备**　使用春季第 4 天或更早的测试存档，准备 3 块原版石头。
- **触发**　春 4 白天查看邮箱，应没有「修补潮位尺」。当晚睡觉。春 5 早上读任务信，查看日志里的目标「把三块石头交给罗宾。」
- **反例**　先只带 2 块石头接近罗宾。任务应保持未完成，钱包不应增加 185 金。若游戏把石头当普通礼物，可从当天存档重新开始正例。
- **通过条件**　手持 3 块石头与罗宾互动。确认交付数量、致谢和任务完成状态。领取奖励后钱包应增加 185 金。再交谈并过夜，确认不能再次领取这笔钱。

### 5．一张地图能走进去，也能走回来吗？

- **准备**　单独加载第 5 例。坐标从左上角 `(0,0)` 起算。镇上入口沿用仓库地图模块的示例位置，实际可达性属于本例验收项。
- **通过条件**　踩镇上 `(29,67)`，应落在石室青色圆环 `(3,5)`。试走房间边缘的石墙，应被挡住。走到紫色菱形 `(8,3)` 应能自由移动。
- **返回检查**　踩金色箭头 `(3,6)`，应回到镇上 `(29,68)`。松开方向键后应留在镇上。再走一趟，确认入口可重复使用。

![石室预览。青色圆环为落点，金箭头为出口，紫色菱形为第六例的刷怪位置。](assets/room-preview.png)

### 6．战斗地图能分清普通掉落和首次通关奖励吗？

- **准备**　单独加载第 6 例。带上武器，留出捡石头的空间。通过一个清晨刷新后进入地牢，记下入场金币。
- **生成检查**　应出现一只紫色史莱姆。紫色菱形是生成位置，怪物发现玩家后可能移动。只在屋里走动或离开，钱包应保持原值。
- **首次击败**　捡起掉落的原版石头。钱包应比击败前增加 175 金。核对生成包内 FTM 配置的生命 32、基础接触伤害 4、战斗经验 6。角色防御会影响实际受伤量。
- **次日复验**　通过箭头离开。过夜存档，再退回标题读档。记录当前余额，再进地牢击败当天的史莱姆。应有常规掉落，额外金币为 0。若重复得到 175 金，记录为失败。

按 `launch` 打印的 `patch export` 指令导出数据。若要把结果写入运行记录，使用模块对应的导出参数和人工标记。第 1 例用 `--purchase`，第 2 例用 `--craft`，其余用 `--play`。 [记录游戏验收](../../docs/MODULES.md)

## 四条腿鱼既能买又能钓

这个组合用例通过 `project new` 运行。输入包括[中文需求](requests/07-fish-shop.txt)和[现有鱼图标](assets/four-legged-fish.png)。在仓库根目录执行以下命令，可用固定分工在本地生成 ZIP。

```powershell
uv --no-cache run --offline python -X utf8 -m mod_factory project new --project .\runs\fish-shop-local --mod-id Demo.FourLeggedFish --request-file .\examples\playtests\requests\07-fish-shop.txt --asset 'icon=.\examples\playtests\assets\four-legged-fish.png' --plan .\examples\playtests\project-fish-shop.plan.json
```

下面的命令让已配置的模型在新项目中拆解同一份需求。

```powershell
uv --no-cache run --offline python -X utf8 -m mod_factory project new --project .\runs\fish-shop-model --mod-id Demo.FourLeggedFish --request-file .\examples\playtests\requests\07-fish-shop.txt --asset 'icon=.\examples\playtests\assets\four-legged-fish.png'
```

1. 根据项目返回的 `release.zip` 找到压缩包。在安装了 SMAPI 和 Content Patcher 的测试环境中，将包内的 `[CP] Demo.FourLeggedFish` 文件夹解压到 `Mods`。两种运行方式使用同一个模组 ID，每次加载其中一份。
2. 用 SMAPI 启动游戏并打开测试存档。在 SMAPI 控制台运行 `patch summary Demo.FourLeggedFish`。分别运行 `patch export Data/Objects`、`patch export Data/Fish`、`patch export Data/Locations` 和 `patch export Data/Shops`。检查鱼的物品键、海滩条目和威利库存是否一致。[Content Patcher 作者的调试说明](https://github.com/Pathoschild/StardewMods/blob/stable/ContentPatcher/docs/author-guide/troubleshooting.md)
3. 在威利营业时购买一条四条腿鱼。确认钱包减少 100 金，再检查背包中的名称和图标。换一个营业日，确认仍可购买。
4. 夏季雨天在海滩使用普通鱼竿，避开训练竿和魔法鱼饵。从 9:00 开始尝试，在 16:00 前结束。对照导出数据检查晴天及 16:00 的排除条件。记录成功钓获或实际尝试次数，保留受测 ZIP 的哈希。

## 素材来源

鱼图标复用仓库里的四条腿鱼样图。行走图、图块和地图为本组用例绘制。阿澜的立绘用内置 ImageGen 生成后按最近邻采样为 64×64，保留透明背景。以下为立绘提示词。

> Original pixel-art game dialogue portrait for a cozy farming RPG. Bust of an adult East Asian woman, lighthouse mapmaker, warm dark-brown bob haircut under a teal knitted beanie with a folded brim, a saffron scarf, teal work jacket, friendly slight smile, looking left in three-quarter view. Square single portrait, unframed transparent background. Design as a crisp low-resolution 64×64 sprite enlarged by integer nearest-neighbor blocks. Bold readable silhouette, 12-color earth and marine palette, hard edges, no lettering, no gradients, no borrowed game characters. Head and shoulders occupy nearly all of the square, a few pixels of breathing room above her cap.
