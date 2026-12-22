# 星露工坊工作台

工作台服务只监听本机回环地址。前端使用浏览器原生模块。安装版和源码版都无需安装 Node.js。浏览器自动化测试单独使用 Playwright。

## 怎样读代码

| 职责 | 入口 | 检查点 |
|---|---|---|
| 页面和模型设置 | [app.js](../mod_factory/web/app.js)、[ui.js](../mod_factory/web/ui.js) | 启动时读取能力和上限。测试连接不会写入配置。 |
| 草稿与素材 | [workspace.js](../mod_factory/web/workspace.js)、[workbench_assets.py](../mod_factory/workbench_assets.py) | 分文件上传。检查格式和尺寸。用内容摘要去重。引用素材时再检查内容。 |
| 操作和进度 | [project.js](../mod_factory/web/project.js)、[workbench_policy.py](../mod_factory/workbench_policy.py) | 详情页按服务端返回的操作列表显示按钮。服务端在锁内重新检查条件。 |
| 调度和恢复 | [workbench.py](../mod_factory/workbench.py)、[project.py](../mod_factory/project.py) | 规划后等待确认。确认绑定到项目、需求和方案。重做任务时保留独立任务的结果。 |
| 成品修订 | [versions.js](../mod_factory/web/versions.js)、[project_revision.py](../mod_factory/project_revision.py)、[提示词](../prompts/project-revision.md) | 模型提议修改。服务端检查引句和方案，再计算直接修改及其下游任务。 |
| 版本与试玩 | [project_versions.py](../mod_factory/project_versions.py)、[game.py](../mod_factory/game.py) | 比较方案与素材，按版本下载 ZIP，校验历史成品和关联记录。 |
| 模型用量 | [workbench_limits.py](../mod_factory/workbench_limits.py)、[provider.py](../mod_factory/provider.py) | 在请求发出前记一次调用。收到响应后累计服务报告的用量。 |

## 本地接口

`GET /api/bootstrap` 返回 `api_version: 2`、工作区标识、上限、项目列表、目录和配置状态。前端按 `capabilities` 中的 `directory`、`local_model` 和 `formats` 展示本地功能。API Key 始终不在响应中。

本地写请求使用 JSON 和 `X-Workbench: local`。请求体最大为 64,000,000 字节。浏览器逐个上传文件，每个文件最大为 24,000,000 字节。一个草稿最多引用 48 份素材。部分格式有更低的上限。

| 请求 | 行为 |
|---|---|
| `POST /api/probe` | 按候选地址、模型和密钥测试连接。沿用环境变量优先级。传空对象时使用当前配置。 |
| `POST /api/settings` | 按服务地址保存配置。 |
| `POST /api/library` | 接收 `alias`、`name` 和 Base64 编码的 `data`。返回素材编号和元数据。相同内容复用首份记录。 |
| `GET /api/library` | 列出本机工作区的素材。用 `GET /api/library/{id}` 预览 PNG。 |
| `POST /api/projects` | 按 `draft_id`、`revision` 提交当前消息和素材。已有素材可以用 `{"alias":"icon","library":"素材编号"}` 引用。默认 `review_plan=true`、`generate_missing=false`。 |
| `GET /api/projects/{id}` | 返回当前版本、可执行操作、任务、素材缺口、用量与检查结果。 |
| `POST /api/projects/{id}/{action}` | 提交下表中的操作。接受后返回 202。客户端重新读取项目状态。 |
| `GET /api/projects/{id}/download`、`GET /api/projects/{id}/previous` | 下载当前或上次保留的 ZIP。服务端检查目录和摘要。 |
| `GET /api/projects/{id}/versions/{number}/download` | 下载指定成品。历史版本还会检查快照摘要。 |
| `GET /api/projects/{id}/compare/{before}/{after}` | 按两个成品编号返回方案字段、素材摘要、受影响任务、ZIP 是否一致和两版检查结果。 |

每个项目写操作都携带 `expected_version` 和 `operation_id`。版本取自最新详情的 `version`。操作编号使用去掉连字符的 32 位小写十六进制 UUID。示例为 `POST /api/projects/{id}/generate` 的请求体。

```json
{
  "expected_version": "从项目详情复制的版本",
  "operation_id": "813e6d2904d64ff8a8c46c01716e94b4",
  "aliases": ["portrait"]
}
```

| 操作 | 附加字段 | 约束 |
|---|---|---|
| `confirm` | 无 | 只允许确认没有未覆盖目标的待确认方案。 |
| `replan` | `request` | 提供完整需求。修改后的需求需通过判断。已打包项目不允许重新规划。 |
| `revise` | `text` | 发送成品修订要求或补充回答。项目详情的 `edit` 包含本轮对话。模型明确修改内容且方案通过检查后，才会出现 `diff`。 |
| `apply` | 无 | 只接受已预览的修改。服务端重新检查原版本、差异和任务范围。 |
| `discard` | 无 | 放弃本轮修订。已有成品保留。 |
| `restore` | `number` | 传入历史成品的正整数编号。恢复会清除尚未发布的修改。 |
| `answer` | `text` | 只回答当前规划问题。 |
| `assets` | `files`、`replace` | 目标必须是已有素材或方案要求的素材。替换必须显式传入 `replace=true`。 |
| `generate` | `aliases` | 只补画指定的缺图。有可复用素材时先处理素材匹配。 |
| `preference` | `generate_missing` | 更新后续制作的自动补图选项。 |
| `pause`、`resume` | 无 | 暂停针对当前运行。调度器在任务和补图之间检查暂停请求。 |
| `retry`、`service` | 前者传 `task` | 重试失败任务或恢复模型服务。 |
| `organize` | `favorite` 或 `archived` | 归档保留所有文件。恢复项目后可继续修改。 |
| `limits` | `limits` 和可选的 `prices` | 调整已有项目的用量上限和估算单价。 |

项目的 `workbench.json` 记录已接受的写操作及其请求摘要。重复请求命中回执时不会再次启动任务。回执定期清理，过期请求仍受版本限制。暂停只针对当前运行，不会延续到下一次运行。遇到 409 或连接中断，先重新读取项目，核对最新状态。打开本机目录的 `directory` 接口独立于项目修改操作。

## 修改和恢复成品

1. 打开已通过 ZIP 检查的项目。在「继续修改」说明对象和目标值。工作台将当前任务、对应模块的字段与约束、最近 8 轮已发布的修订对话和本轮消息发给配置的模型。未发送的修订保存在当前标签页的会话存储中。
2. 根据追问补充要求。比如先说“改成 200 金”，再说“改威利鱼店的买价”。模型须为字段引用本轮对话原文。程序检查字段、值、买卖方向、对象引用、依赖和写入冲突。对话修改的范围限于现有任务的方案字段。需要替换素材时，先完成或放弃修订。
3. 核对「重新制作」和「沿用」两栏。确认后，工作台使用 `revision-work.json` 记录进度。程序检查沿用的产物，重做受影响的任务。新版通过 ZIP 检查后，程序才更新 `project.json`。暂停或打包失败时，可以继续下载原成品。再次确认同一份预览时，程序会检查并沿用已完成的任务。重新发送修订要求会生成新的预览。
4. 查看「本版建议复测」和「版本记录」。新生成的 ZIP 从待试玩开始。使用 CLI 记录试玩结果后刷新页面。字段和素材对比只展示方案层的变化。即使方案相同，两版 ZIP 的内容仍可能不同。非价格改动还会提示核对玩法条件。
5. 如需恢复旧版，先下载或比较目标版本，再点击「恢复」。程序会检查快照、方案、ZIP、素材和关联的试玩记录。恢复会沿用当时的 ZIP 和检查结果，保留后续成品和累计用量。备份时请复制整个项目目录，包括 `versions/`、`attempts/`、`assets/`、`releases/` 和 `game-tests/`。

详情中的 `versions[].number` 对应页面的 V1、V2 等成品编号。`version` 用于检测并发修改。项目文件的 `revision` 还会随重新规划和素材修改而增加。这三个值用途不同。旧项目从当前成品开始记录版本。过去只保留 ZIP 的成品仍可通过原下载入口访问，缺少快照时无法还原分工。

## 用量与恢复

草稿的 `usage.json` 在建项时随项目复制。工作台的需求判断、规划、内容编写、修订预览、补图及实际发出的重试都计入模型调用。补图按尝试的图片数计数。测试连接独立于项目。模型用量设置不限制另行发起的 CLI 调用。

- 默认上限为 60 次请求、500,000 个已报告的 Token 和 8 张图。可分别调至 500 次、5,000,000 个 Token 和 48 张图。任务数量沿用规划器的 100 项限制。
- Token 上限在下一次请求前生效。最后一次响应可能使总量超过上限。未报告用量或请求中断时仍计一次调用。没有输入、输出明细的请求不计入费用估算。估算按当前单价重算整个项目，服务商账单可能不同。
- 点击暂停后，已发出的请求仍可能完成并产生费用。关闭浏览器不会终止服务。重启服务后请在「我的项目」检查状态，再恢复或重试未完成任务。
- 替换已打包项目的素材时，工作台先保存上次成品。若新素材不合要求，可从「版本记录」下载或恢复旧版。

## 回归检查

先运行 Python 测试。浏览器测试另需 Node.js、可供 `require("playwright")` 加载的 Playwright 和 Chromium。已有兼容浏览器时，可以用 `MF_BROWSER_PATH` 指定可执行文件。设置 `MF_SCREEN_DIR` 可以保存截图。

```powershell
python -X utf8 -m unittest discover -s tests -q
python -X utf8 tests/browser_workbench.py
python -X utf8 tests/browser_workbench.py --hosted
```

浏览器测试使用临时工作区、固定的需求判断结果、四条腿鱼方案和模拟修订答复。测试实际调用任务进程、打包器和下载接口，检查追问、预览、比较、旧版下载和恢复。它不使用个人模型配置，也不启动游戏。安装包检查命令为 `python -X utf8 tests/smoke_release.py dist`。

## 单机多账户试用

本机服务没有账户隔离。不要将它直接暴露到公网。使用独立的 `hosted serve` 入口试用多账户模式。浏览器测试的 `--hosted` 参数会创建两个临时账户，检查登录、生成、修订、用量、退出和跨账户隔离。详见[托管命令、数据与部署边界](HOSTED.md)。

托管版固定使用 `skills-only`。在接入商业用途的资料前核实授权。参见[素材和第三方来源](../THIRD_PARTY_NOTICES.md)。
