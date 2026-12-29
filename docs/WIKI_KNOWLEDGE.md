# 本地 Modding Wiki 知识库

输入中文玩法需求或英文字段名，工作台会从本地英文 Wiki 返回原文章节。生成阶段只访问本地索引，模型 API 沿用原有配置。

使用 `mod-factory --knowledge skills-only workbench --open` 时，工作台在打开索引前停止 Wiki 检索，并按 Skill 继续规划。该模式也会阻止同步 Wiki 和将旧任务已采纳的 Wiki 引文传给模型。用户自己输入或导入的材料仍按实际来源核对许可。[许可与来源](../THIRD_PARTY_NOTICES.md)

## 已下载的范围

默认来源是英文 Wiki 的公开离线镜像，使用 **2025 年 4 月的 v1.2.0**，提交为 `90c114057827d22c9b8229c3951656fb5cceb9d8`。这个版本的 Modding 目录列出 140 份 HTML。按原页名和修订号整理后共有 133 篇正文，另有 6 份重复记录和 1 个空草稿。每个页名保留目录中最高的修订号。这个计数只描述该镜像。游戏百科的普通条目、讨论页和外部框架的 GitHub 文档另有各自来源。 [Wiki 的 Modding 入口](https://stardewvalleywiki.com/Modding:Index) · [镜像版本说明](https://github.com/cristinakity/offline-stardew-valley-wiki/releases/tag/v1.2.0)

Wiki 文字由 Stardew Valley Wiki 贡献者撰写。镜像的内容许可说明列出 CC BY-NC-SA 3.0，个别内容可能另有标注。本地索引将正文分段，每段保留原始页面修订链接。缓存位于 Git 忽略的 `.wiki-cache/` 目录。分享摘录或包含正文的运行记录时，应保留来源并核对适用许可。 [镜像的内容许可](https://github.com/cristinakity/offline-stardew-valley-wiki/blob/master/CONTENT-LICENSE.md)

## 同步和查看

在仓库根目录运行以下 PowerShell 命令。

```powershell
uv --no-cache run --offline python -X utf8 -m mod_factory wiki sync
uv --no-cache run --offline python -X utf8 -m mod_factory wiki status
uv --no-cache run --offline python -X utf8 -m mod_factory wiki search "夏季雨天在海滩钓到的鱼，在威利的鱼店出售"
uv --no-cache run --offline python -X utf8 -m mod_factory wiki search "FriendsAndFamily" --limit 2
```

- **同步镜像。** 首次运行下载目录和正文。程序校验固定目录的 SHA-256 和每份原文的 Git blob 哈希。再次运行时复用通过校验的文件。Python 需要支持 SQLite FTS5。
- **从 Wiki 官网更新。** 运行 `uv --no-cache run --offline python -X utf8 -m mod_factory wiki sync --source official`。此命令通过 MediaWiki API 分页读取英文 Modding 命名空间，跳过重定向，再按修订号下载正文。本次在此环境直接访问官网返回 HTTP 403，实际采用了镜像。两个来源都在完整建库后才替换索引。以后再次运行默认同步会切回固定镜像。
- **查看本机内容。** `wiki status` 给出缓存位置、来源、索引时间、页面数和段落数。检索结果的 `raw_file` 是相对于缓存目录的原文路径。`MOD_FACTORY_WIKI_DIR` 可指定另一处缓存，所有入口都会读取该目录。

## 从玩家原文到分工

1. **模型先选 Skill。** 项目入口提供需求原文、世界概述、全部可用模块的能力范围、候选 Skill 简介及其与模块的对应关系。单模块入口只提供指定模块，并附上候选 Skill 正文。每项目标保留原文引句、含义、模块及选用 Skill 的理由。模型分别标注排除项、需要澄清的目标和能力缺口。程序检查引句是否覆盖原文、所选 Skill 是否属于对应模块。
2. **程序按目标检索。** 每个实现目标分别使用模型给出的查询词和对应的原文引句，每次最多取三篇。程序合并相同摘录，保留每次查询中的排名、匹配方式和快照信息。中文词表、游戏资源路径及 SQLite FTS5 的 BM25 排序提供候选。完全相同的查询只执行一次。原文中的排除项跳过检索。
3. **模型复核候选。** 每批最多四个有具体候选的目标，可为其中一项目标补查一次。项目复核保留全部可用模块的简介，只展开本批目标涉及的模块字段和选中的 Skill 正文。模型结合需求原文、约束、候选排名和摘录作出判断。采纳引文时须返回本目标的候选 ID 和逐字引文。程序检查 ID 的归属和引文内容。只命中模块参考页时按 Skill 继续。
4. **程序按复核决定规划。** 模型可以采纳引文、按 Skill 继续、纠正误判的排除项、改选登记过的 Skill、提出问题或标明能力缺口。改选时必须给出新的含义和理由，旧候选全部舍弃。规划和补丁生成只接收通过检查的引文。自动项目的每个任务须对应已选模块的实现目标。
5. **按玩家原话核对方案。** 在生成候选方案前，模型单独读取相关目标，提取事件好感门槛、角色雨天日程和禁止改动。程序把这些条件与方案比较。方案写错两心门槛或改错角色时，规划器会收到实际差异并重新提交。Wiki 负责提供游戏规则，玩家指定的角色和数值来自原话。[检查范围及状态](PROJECT_WORKFLOW.md#玩法条件怎样影响派工)

例如，“姐妹俩下雨就待在家，不要新增送礼玩法”可拆成雨天日程和送礼排除项。模型可以给日程目标填写 `Characters/schedules rain2`。即使原文的检索结果包含送礼文档，复核也可以舍弃这段资料。若玩家实际要求“让角色拒绝收礼”，模型需要把改变角色行为登记为实现目标。

## 查不到资料或存在冲突时

- **可按 Skill 实现。** 缺索引、索引损坏、没有命中、仅有模块参考页、候选无关，或复核输出经重试仍无效时，该目标可进入 `skill_only`。规划继续使用原文、Skill 和模块约束，Wiki 引文为空。程序保留本批中已通过检查的决定。模型修复时可以只提交其余目标，先前确认的排除项和引文继续有效。模型鉴权错误和服务明确要求的退避沿用已有的服务恢复流程。
- **玩家需要决定。** 单模块返回 `needs_input`，项目返回 `waiting_input`。项目可用 `project answer` 回答后再 `resume`。本轮问题与回答一同进入下一次匹配。
- **超出能力。** 单模块返回 `unsupported`。多模块方案用 `uncovered` 保留目标和原因，受支持的任务仍可执行。
- **已有分工。** 使用 `--plan` 或恢复旧版已接受的分工时，程序沿用固定模块和方案。本轮候选记录为 `unreviewed`，不传给补丁生成模型。自动分工恢复时优先读取原规划尝试的复核记录，再尝试项目根目录的同哈希副本。如果两份都无法核验，记录 `review_unavailable` 并沿用已检查的分工。

## 审查一条需求

| 文件 | 查看内容 |
|---|---|
| `intent.json` | 第一次模型匹配。检查原话、理解的含义、实现或排除的目标、模块和 Skill。 |
| `wiki-candidates.json` | 各目标的查询词、状态和候选。`ranks` 保留每次召回的顺位和匹配方式。 |
| `wiki.json` | 最终决定、理由、未采用的候选 ID、采纳的引文和修订号。改选 Skill 的目标标记 `review_action=rematch`。自动项目进入分工后还保存按最终目标核对的 `prices`。 |
| `conditions.json` | 独立提取的条件、逐轮方案核对结果及仍待核对的原文。自动项目把最终结果写入同一次规划的 `wiki.json`，任务只取得适用于自己的检查结果。 |
| `calls/*.json` | 实际发给模型的输入、输出和修复记录。 |

单模块把这些记录放在运行目录。自动项目把记录放在 `attempts/planner/<次数>/`，模型调用在该目录的 `run-*/calls/` 下。项目根目录的 `wiki.json` 供快速查看。任务尝试的 `wiki.json` 只保留适用于该任务的分工记录。新流程适用于新调用，先前运行的文件保留原有格式。

| 检索状态 | 审查时怎样理解 |
|---|---|
| `matched` | 命中主题、正文或指定页名。对照 `excerpt`、`section`、`revision` 和 `url` 核对具体规则。 |
| `module_reference` | 只找到了该模块登记的参考页。该条需求是否受支持仍需看正文和模块能力。 |
| `no_match` | 本地索引没有找到对应内容。模型会收到空结果。 |
| `not_synced` | 当前目录还没有可用索引。已有生成流程可以继续，模型会收到缺库状态。运行 `wiki sync` 后重新生成可取得正文。 |
| `unavailable` | 生成时读取索引失败。查看该次查询的 hint，可用 `wiki sync` 重建索引。 |

Wiki 可能记载引擎支持、当前模块尚未实现的玩法。规划器仍须按已注册的模块分工，检查器仍须核对字段、引用、素材和生成的补丁。运行报告分别记录静态检查和游戏内验收结果。 [模块边界](MODULES.md) · [项目调度](PROJECT_WORKFLOW.md)
