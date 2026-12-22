# 单机多账户工作台

`hosted` 适合在一台机器上试用多账户工作流。它有独立的登录入口、数据目录和任务队列。默认只监听 `127.0.0.1:8766`。原来的 `workbench` 仍供本人在本机使用，不需要登录。

## 从源码启动

在仓库根目录运行以下命令。第一次创建账户时，终端只显示一次访问码。请单独保存。不要把访问码写入仓库、命令参数或网页地址。

```powershell
uv --no-cache run --no-project --offline python -B -X utf8 -m mod_factory hosted account alice
uv --no-cache run --no-project --offline python -B -X utf8 -m mod_factory hosted serve
```

1. 在浏览器打开 <http://127.0.0.1:8766/>。输入访问码。
2. 点击「运行离线示例」。完成后下载 ZIP。示例使用随附的地牢方案，不调用外部模型。
3. 点击侧栏底部的账户名，查看当日剩余额度所依据的用量和上限。点击「退出登录」结束会话。
4. 用另一个账户登录。确认项目、草稿和素材库只显示当前账户的内容。

安装版可将命令开头至 `-m mod_factory` 的部分替换成 `mod-factory`。可在 `hosted` 前加 `--workspace 目录` 指定工作区。请为每条管理命令使用相同的工作区。托管数据写入工作区下的 `hosted-data/`，和本地版的 `runs/` 分开。

## 配置模型

只有服务管理员可以配置托管模型。服务启动时读取以下环境变量。它不读取本地版的 `config.json` 和 `MOD_FACTORY_API_KEY`。

| 环境变量 | 用途 |
|---|---|
| `MOD_FACTORY_HOSTED_BASE_URL` | 模型服务地址。远程地址使用 HTTPS。本机模型可使用回环 HTTP 地址。 |
| `MOD_FACTORY_HOSTED_MODEL` | 模型名。启用模型时，与地址一起提供。 |
| `MOD_FACTORY_HOSTED_API_KEY_FILE` | 由管理员或密钥服务提供的 UTF-8 密钥文件。请放在仓库和工作区外。 |
| `MOD_FACTORY_HOSTED_API_KEY` | 由进程环境提供的密钥。和密钥文件二选一。免鉴权的本机模型可以都不提供。 |

修改配置后重启服务。托管模式只使用项目内的 Skill，不查询个人 Wiki 缓存。浏览器不能改地址、测试模型连接、调整服务端配额或打开服务器目录。

上传素材支持 PNG、TMX、OGG。工作台按格式检查文件，再存入当前账户的素材库。单个文件最多 24 MB。单次操作引用的素材库文件合计最多 64 MB。需要运行时 DLL 的 `interface` 和 `balance` 会标为「仅限本地」，规划时从可用模块中移除。其余 32 个模块仍需按各自要求安装游戏框架和提供素材。

## 管理账户与用量

以下命令使用安装版。请将示例账户名替换为实际账户名。账户名使用 1 至 40 个英文字母、数字、下划线或连字符。

```powershell
mod-factory hosted accounts
mod-factory hosted account bob --calls 80 --tokens 300000 --images 5 --jobs 120 --storage-mib 256
mod-factory hosted account bob --adjust --calls 100
mod-factory hosted account bob --rotate
mod-factory hosted account bob --disable
```

- `accounts` 只列出账户名、启用状态和配额。创建账户和 `--rotate` 会生成新访问码。`--rotate` 会结束已有会话，也可用来重新启用账户。
- `--adjust` 保留访问码、会话和累计用量。只修改指定额度。
- `--disable` 停用访问码，结束已有会话，取消排队任务。已经发出的请求可能仍会完成。账户数据保留。
- 每个账户默认每天可提交 250 次操作、请求模型 120 次、补图 16 次，已报告 Token 上限为 1,000,000。计数按 UTC 日期分开。上传和新提交的队列操作计入操作次数。单个项目仍有独立的用量上限。实际发出的重试也计入调用次数。
- 模型请求发出前记一次。最后一次响应可能超过 Token 上限，缺少用量的响应不能补计 Token。请用服务商账单核对实际费用。
- 默认存储准入上限为 512 MiB。工作台在提交前检查账户文件和本次上传或引用的文件。打包、尝试记录及运行中产生的文件仍可能使总量超过上限。该统计不包含数据库和备份。生产部署还需要文件系统或对象存储的硬配额。

## 任务执行与恢复

每个账户同时允许一项排队或执行中的工作流操作。服务默认使用两个工作线程，可用 `--workers` 设置 1 至 8 个线程。一个数据目录只能由一个服务实例运行。

| 情况 | 处理方式 |
|---|---|
| 重发同一个操作 | 同一账户、编号和请求内容返回原任务。复用编号提交不同内容会返回 409。 |
| 排队期间点击暂停 | 取消尚未开始的任务。运行中的任务沿用工作台的暂停机制。 |
| 关闭页面 | 服务继续处理。重新登录后可查看项目和已提交的草稿。未发送的草稿只保存在当前标签页的会话存储中。 |
| 服务重启 | 继续领取已排队任务。已开始的任务标为中断。请先核对项目、草稿和用量，再决定是否继续。 |
| 额度耗尽 | 后续请求会被阻止。次日或管理员调整额度后，再从项目或草稿继续。 |

服务端用 SQLite 保存账户、会话摘要、配额和任务。各账户的项目、草稿、素材、版本快照和成品位于 `hosted-data/.users/` 下的独立目录。请限制整个数据目录的文件系统访问权限。不要用静态文件服务器发布此目录。

## 备份与恢复

先停止服务，暂停账户管理操作。备份目标须为托管数据目录之外的新目录。备份包含用户需求、素材、模型调用记录和产物。请按私有数据保存备份。

```powershell
mod-factory hosted backup .\hosted-backups\first
mod-factory --workspace .\restored hosted restore .\hosted-backups\first
mod-factory --workspace .\restored hosted accounts
mod-factory --workspace .\restored hosted account alice --rotate
mod-factory --workspace .\restored hosted serve
```

程序核对文件清单和数据库完整性，然后将结果写入新的 `hosted-data/`。已有目录不会被覆盖。备份清除登录会话和访问码摘要，保留账户、配额、项目和历史版本。恢复后需要逐个重新签发访问码。未完成的任务会标为中断。模型密钥由部署环境单独提供。

## 代码与接口

| 入口 | 职责 |
|---|---|
| [hosted_admin.py](../mod_factory/hosted_admin.py) | 命令、账户管理、停服备份与恢复。 |
| [hosted_http.py](../mod_factory/hosted_http.py) | 登录、退出、来源和会话检查。先确定账户，再访问该账户的工作台。 |
| [hosted_store.py](../mod_factory/hosted_store.py) | SQLite 事务、任务领取、操作去重、额度和会话。 |
| [hosted.py](../mod_factory/hosted.py) | 按账户选择目录、校验素材、执行任务。复用本地工作台的需求判断、规划、修订和打包逻辑。 |
| [workbench_limits.py](../mod_factory/workbench_limits.py) | 关联项目和账户的用量。任务子进程也按同一账户记账。 |

登录使用 `POST /api/login`。请求使用 JSON、同源 `Origin` 和 `X-Workbench: hosted`。请求体只需提供 `code`。登录后使用 HttpOnly 会话 Cookie，会话有效期 12 小时。读取 `GET /api/bootstrap` 后，后续写请求须带上 `X-Workspace`，值取自响应中的 `workspace`。该字段用来拦截切换账户后的旧页面。资源归属始终由服务端会话决定。

创建草稿或项目、运行示例时，提交 32 位小写十六进制 `operation_id`。创建草稿还须提供相同格式的 `draft_id`。服务返回 202 和 `wait_for_job`。用 `GET /api/jobs/{id}` 读取本账户的任务状态和结果。项目操作沿用[工作台接口](WORKBENCH.md#本地接口)的版本检查。上传走 `POST /api/library`，其他请求只引用已保存的素材。账户用量和退出登录分别使用 `GET /api/usage` 与 `POST /api/logout`。

## 部署边界

目前只完成单机试用。通过 HTTPS 反向代理做内部测试时，可指定 `--origin https://mods.example.org`。代理须保留对应的 Host，浏览器的 Origin 须与配置一致。此时会话 Cookie 带 Secure 标记。服务本身仍只监听回环地址。不要直接发布本地版端口。

面向公网前，还需落实反向代理限流、账户找回、任务进程资源隔离、存储硬配额、数据删除与保留策略、监控告警、恢复演练以及第三方资料授权核对。当前没有支付、订阅或自动扣费功能。
