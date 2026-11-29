# 旧版前端复刻与广告过滤验收

日期：2026-11-29（Asia/Shanghai）。基线为远程 main `2b1b1c783afd27ef960d22a100d3c80a54d3862f`，分支 `feat/ui-parity-resource-filter`。旧版参考固定为 `fae388cf00548cdc9e091e943cb34f2a6bda25a0`，旧仓库无修改。[人工操作手册](../OPERATIONS.md#13-广告图片内容过滤) · [开发计划](../../PLAN.md) · [前端来源](../../frontend/UPSTREAM.md)

## 结果

- 前端：156 对主矩阵 + 3 对真实错误/原生触摸补充，共 **159 对截图，UI 差异像素总数 0**；共比较 172,791,120 个 UI 渲染像素。浏览器 Chromium `159.0.8154.6`，同一比较两端视口、DPR、主题和状态一致，无页面脚本错误。
- 广告：真实 297.jpg 原件、改名、缩放、重编码 **4/4 自动排除**。002 的 11 张及追加授权 001 的 47 张正常图片，共 **58 张，误判 0、疑似误报 0**。001/002 两个真实源目录各发现同一广告 1 张。
- 疑似分支：真实样本亮度变化 18% 的副本进入 review（dHash 距离 3、aHash 距离 6、颜色 RMSE 0.096177），实际 prepare 被阻止；SHA-256 include/exclude 人工决定匹配通过。分数是相似证据，非概率。
- 002 生成并复核 11 张正常图片、33 个变体附件；001 为 47 张、141 个附件。全广告目录保留报告并阻止生成，无广告目录正常生成。源图摘要前后相同；未删除或修改源文件。
- 本分支正式索引已移除广告的三种变体引用，仅包含 002；33 个远程附件已只读核验通过。没有上传或发布广告测试样本、没有发布 001。

## 像素方法与统计

参考站点直接编译旧提交的原始源码、样式和交互。使用旧版真实 001/002 索引子集及原始 Release 地址；目标由真实原件生成的 HD 回执构建。没有请求拦截、伪造响应、合成图片或占位资源。页面和图片均通过真实 HTTP 读取并等待解码。加载状态通过延后真实文件读取产生。

保存原始截图后，仅在用于比较的截图中隐藏 `.image-frame img` 的绘制，以及必要新增的版本选择控件；布局保持原样。**封面编号、图片张数、悬停文字、状态文字、按钮、边框、圆角仍参与完整截图逐像素比较**。没有容差、颜色阈值或整块覆盖 UI 的图片遮罩。差异 PNG 黑色表示一致。JSON 同时保留原始截图差异数、图片和控件矩形及完整 UI 比较面积。

| 同环境组合 | 截图对数 | UI 差异像素 |
| --- | ---: | ---: |
| 1440x900-dpr1-light | 13 | 0 |
| 901x900-dpr1-light | 13 | 0 |
| 900x900-dpr1-light | 13 | 0 |
| 761x900-dpr1-light | 13 | 0 |
| 760x900-dpr1-light | 13 | 0 |
| 651x900-dpr1-light | 13 | 0 |
| 650x900-dpr1-light | 13 | 0 |
| 421x900-dpr1-light | 13 | 0 |
| 420x900-dpr1-light | 13 | 0 |
| 390x900-dpr1-light | 13 | 0 |
| 1440x900-dpr2-dark | 13 | 0 |
| 390x844-dpr2-dark | 13 | 0 |
| 实际 HTTP 404、1440/390 原生触摸滑动 | 3 | 0 |

每组 13 个状态：首页加载、首页、搜索、空搜索、排序、收藏、相册加载、详情、大图、下一张、末张、历史和主题切换。另验证 Home/End/方向键、Escape、焦点恢复、三版本实际加载与下一张恢复预览、横向无溢出。实际 HTTP 404 由真实文件缺失触发，恢复真实文件后“重新加载”成功。

[完整像素统计](ui-parity-resource-filter/pixels.json) · [交互统计](ui-parity-resource-filter/interactions.json) · [代码/配置摘要与总计](ui-parity-resource-filter/manifest.json)

## 截图、差异图

以下均为隐藏实际图片绘制后、保留完整 UI 的截图；真实未隐藏截图保存在本机 `work/ui-filter/pixels-layout-final/`，未随代码公开资源图片。

| 场景 | 旧版 | 高清版 | 差异 PNG |
| --- | --- | --- | --- |
| 桌面首页 | [截图](ui-parity-resource-filter/desktop-home-legacy.png) | [截图](ui-parity-resource-filter/desktop-home-hd.png) | [差异图](ui-parity-resource-filter/desktop-home-diff.png) |
| 移动首页 | [截图](ui-parity-resource-filter/mobile-home-legacy.png) | [截图](ui-parity-resource-filter/mobile-home-hd.png) | [差异图](ui-parity-resource-filter/mobile-home-diff.png) |
| 移动详情 | [截图](ui-parity-resource-filter/mobile-album-legacy.png) | [截图](ui-parity-resource-filter/mobile-album-hd.png) | [差异图](ui-parity-resource-filter/mobile-album-diff.png) |
| 移动预览 | [截图](ui-parity-resource-filter/mobile-preview-legacy.png) | [截图](ui-parity-resource-filter/mobile-preview-hd.png) | [差异图](ui-parity-resource-filter/mobile-preview-diff.png) |
| 深色移动 DPR 2 | [截图](ui-parity-resource-filter/dark-mobile-preview-legacy.png) | [截图](ui-parity-resource-filter/dark-mobile-preview-hd.png) | [差异图](ui-parity-resource-filter/dark-mobile-preview-diff.png) |
| 深色桌面 DPR 2 | [截图](ui-parity-resource-filter/dark-desktop-preview-legacy.png) | [截图](ui-parity-resource-filter/dark-desktop-preview-hd.png) | [差异图](ui-parity-resource-filter/dark-desktop-preview-diff.png) |
| 原生触摸滑动 | [截图](ui-parity-resource-filter/mobile-swipe-legacy.png) | [截图](ui-parity-resource-filter/mobile-swipe-hd.png) | [差异图](ui-parity-resource-filter/mobile-swipe-diff.png) |

移动端旧版与高清版对照（保留封面编号和张数）：

![旧版移动首页](ui-parity-resource-filter/mobile-home-legacy.png)
![高清版移动首页](ui-parity-resource-filter/mobile-home-hd.png)

## 广告样本与实际测试

真实样本 SHA-256：`2b8a313d2555baf4d408314eab5023f9abb40d2022b8e7c17b56d1f99099be55`。原样本不加入仓库或静态站点。检测使用 SHA-256 + dHash256/aHash256 + 颜色统计，不依据文件名、尺寸或大小。

[002 及四类真实变体报告](ui-parity-resource-filter/resource-filter.json) · [001 全目录报告](ui-parity-resource-filter/scan-001.json)。提交的报告仅保留文件名和摘要，完整本机报告还记录源路径。多规则追加、重复规则失败后的配置保持及锁恢复已用真实样本实测。

完整 002 外层、分卷、目录回归共 12 项通过（216.093 秒，无跳过）；其中远端上传/下载替身只属于单元回归，不作为实际资源验收。本次实际资源验收依赖上述真实目录、真实变体、真实 HTTP 页面与真实 Release 图片。TypeScript 检查、编译、JavaScript 语法、pip check、站点构建和浏览器烟测通过。正式索引远端核验返回 `valid:true, albums:1, verifiedAssets:33`。

## 保留的失败与修复

- [首轮 936 像素差异](ui-parity-resource-filter/first-control-failure.json)：新增原生版本框比旧关闭按钮矮 1 CSS 像素，DPR 2 深色产生半像素边缘。将该必要控件高度对齐为 35px；没有扩大排除矩形。[差异图](ui-parity-resource-filter/first-control-failure.png)
- 最初整块图片矩形遮罩会覆盖封面 UI，已弃用，不作为最终验收。改为只隐藏图片绘制、比较所有覆盖文字和帧边缘后，[暴露悬停文件名差异 25172 像素](ui-parity-resource-filter/hover-name-failure.json)。适配层恢复旧版显示序号，源文件名仍保存在索引与报告。[差异图](ui-parity-resource-filter/hover-name-failure.png)
- [后续 72 像素帧边缘差异](ui-parity-resource-filter/frame-rounding-failure.json)：旧派生图与 HD 原件的尺寸舍入不同。复用固定旧索引的真实帧尺寸，保持 CSS 和全部 UI 不变。[差异图](ui-parity-resource-filter/frame-rounding-failure.png)
- 测试工具的 Playwright/ExitStack 关闭顺序错误已修正；公开索引烟测的本地/远程 URL 判断已改为依据真实 URL。初次失败文件留在本机原目录。

## 范围及尚未验证

本次浏览器资源验收覆盖明确授权的 001/002，不宣称逐册验证其余 225 册。旧版的 227 册布局元数据已固定复用；仅当图片数量相符时应用，新增/数量变化的相册使用实际尺寸。后续新增资源仍应按实际页面复核。感知识别结论限于本次真实样本及派生变体，未验收裁剪、遮挡和大幅调色。

仅在本地独立分支提交，没有推送、合并、部署、打 Tag 或发布 Release。远程 CI、云端任务和新版 Pages 尚未运行，本地通过不能表述为线上已更新。历史 Release 已存在的广告原件及变体未删除；本分支索引已不再引用，历史附件处理须维护者明确决定。旧版仓库未发生任何修改。
