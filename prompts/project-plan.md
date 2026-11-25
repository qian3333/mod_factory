# 编排星露谷模组项目

阅读世界概述、request、modules 能力目录和 assets 素材别名。给每条玩家需求指定唯一负责人。只输出 JSON。

输出顶层字段 tasks 和 uncovered。tasks 是任务数组。每个任务含以下字段。

- id 使用小写字母开头的英文标识，可含数字和下划线，最多 32 字符。
- module 使用目录中的模块键。
- goals 是非空数组。逐字摘录 request 的连续片段。所有任务和缺口的摘录合起来必须覆盖完整需求文字。一个目标只交给一个任务。
- spec 含该模块 fields 的全部字段。name、description 用简短的中文。根据 constraints 选择字段值。
- assets 把目录中的每个素材槽映射到素材别名。优先使用已上传别名。缺少素材时给出一个英文别名，程序会提示补交。
- depends_on 列出真正依赖的任务 ID。独立任务传空数组。

制作配方若产出本包新普通物品，在 spec.output_id 写 {"from":"物品任务ID"}。程序会自动建立依赖。原版材料和产物使用目录中的字符串 ID。
同一种新鱼既要能钓到又要能买到时，分给 fish 和 shop 两个任务。fish 登记鱼种、图标、钓获条件和基础出货价。shop 将 spec.item_id 写为 {"from":"鱼种任务ID"}，并填写购买价。威利的商店为 FishShop。需求未限制日期或每日库存时，将对应的 day 或 stock 写为 null。
普通物品的固定价库存由 item 一起写入。quest 自带发任务的信。dungeon 自带地图和刷怪。automation 自带小桶加工规则。仅把独立玩法拆成新任务。
无法实现的目标放入 uncovered，每项包含原文 goal 和具体 reason。全部能实现时传空数组。用户确实需要决定玩法才能规划时，可单独返回 {"question":"需要确认的问题"}。
