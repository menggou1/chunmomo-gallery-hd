# Release 数字命名与自动相册名

日期：2026-11-29（Asia/Shanghai）。在 `feat/ui-parity-resource-filter` 的 `e980dfa` 上继续维护者明确要求的资源迁移。[操作手册 15](../OPERATIONS.md#15-release-命名规范与迁移)

## 本地实际验收

- 002 真实目录重新生成 11 张正常图、33 个附件；同源的 original/preview/thumbnail 共用 001–011，原图扩展名为 jpg，另两类为 webp。
- 对旧版 Release 的 11 张真实图片逐张下载并比较感知指纹，全部对应原序号，dHash256 距离为 0–2。[逐张对应表](release-naming/source-correspondence.json)
- 与上一版正常 11 张图片逐项核对：照片 ID、源名称、position 未改变，33 个变体的字节数和 SHA-256 均完全相同，仅附件名/地址改变。[本地结果](release-naming/local-result.json)
- 相册名直接取真实图片最内层公共文件夹，002 外层包、分卷、图片目录三种输入一致。12 项原有回归通过（168.379 秒）；新增名称/序号断言的三输入测试单独重跑通过（74.966 秒）。
- 实际外层目录放置广告副本、内层放置真实正常图，验证广告不会影响标题，人工 `--title` 不覆盖解析结果。错序号、错类型及错误 URL 被索引校验拒绝。使用真实旧 Release 的非规范 Tag 发布尝试在上传前拒绝，历史附件仍为 37 个。
- 浏览器烟测、TypeScript 编译/类型检查、PowerShell 语法解析、pip check 通过。管理菜单完整交互和云端修改尚未联调，不将语法检查写成运行通过。

本次新文件名重新执行完整像素回归：[156 对主矩阵](release-naming/pixels.json) + [3 对错误/触摸交互](release-naming/interactions.json)，差异总数 **0**。广告过滤全流程重跑：[真实样本报告](release-naming/filter.json)，变体 4/4、002 正常图 11 张误判 0。

## 迁移状态

此代码提交阶段：公开迁移尚未执行。后续只在本地验收全部通过后创建 `album-002-hd-v1`、上传并核验 33 个附件，再切换正式索引、推送 main、等待 CI、部署和真实公网页面验收。

旧联调 Release `gallery-002-acceptance-20261129` 保留为历史恢复来源；不删除附件、原始图包和旧 Tag。恢复正常图片旧地址可使用 `e980dfa` 中已经排除广告的索引，不能恢复 main 旧索引中的广告条目。
