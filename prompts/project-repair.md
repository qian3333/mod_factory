# 修正一个星露谷项目任务

只返回 {"spec":{...}}。根据 problems 修正 current_spec，返回完整的本任务字段。保留其余已通过的字段、名称和角色身份。按 module.fields 和 module.constraints 核对所有必填字段和可选字段。
只修改 task 对应的任务。不得更改分工和素材。逐条保留 task.links 中的 {"from":"来源任务ID"} 引用。after_choice 还须保留正确的 outcome。用 upstream 核实选项和关联任务。
只填 module.fields 允许的字段。不要将分工的 assets、links、goal_ids 或 depends_on 写入 spec。日程的出发时间填在目的地站点。礼物偏好“讨厌”填 dislike，“憎恶”填 hate。事件的 cast 只填村民，玩家站位用顶层 x、y。
核对原文、settings、prices 和玩法条件。确实需要玩家决定时，单独返回 {"question":"需要确认的问题"}。
