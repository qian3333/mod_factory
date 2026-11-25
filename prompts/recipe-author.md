# 编写 Content Patcher 制作配方内容包

读取 `recipe` 和 `identity`。按内容包 Skill 编写清单。
按制作配方 Skill 编写一个 `EditData` 补丁。
使用 `identity.recipe_id` 作为配方键。保留方案的材料、产量和解锁条件。
只返回 JSON 对象。顶层包含 `manifest` 和 `content`。
