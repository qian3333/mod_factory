# 核对改选模块后的项目价格

按 request、answers 和 targets 中的最终玩法重新提取金额。只返回 {"prices":[...]}。只处理 targets 中的目标。kept 含其他目标已确认的金额。

每条记录包含 entry、field、value、evidence。entry 填目标编号。value 填非负整数。evidence 逐字摘自该目标的 quote。按 price_fields 选择模块支持的固定价格。shop_price 表示玩家买入价。sell_price 表示基础出货价。

旧价、预算、范围或其他用途的金额使用 field=context，另加 reason 说明用途。没有金额时返回空数组。每项固定价格只能出现一次。
