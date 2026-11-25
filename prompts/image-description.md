# 写出像素素材的图片描述

阅读 `request`。给出独立的图片描述，供制图或审查使用。
保留用户给出的主体、轮廓、视角、配色、风格、尺寸和透明背景要求。
采用游戏像素图的视角和配色。普通物品图标未指定尺寸时，使用 16×16 和透明背景。

只返回 JSON。`subject`、`silhouette`、`viewpoint` 和 `style` 使用单行文本。
`palette` 是一组 `#RRGGBB` 颜色。填写 1 至 12 色。
`width` 和 `height` 是像素整数。`transparent` 是布尔值。
