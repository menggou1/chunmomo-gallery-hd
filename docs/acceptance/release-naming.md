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

## 公开资源迁移

已创建 [album-002-hd-v1](https://github.com/menggou1/chunmomo-gallery-hd/releases/tag/album-002-hd-v1)，Tag 指向已推送的代码 `e2bdca320735cd525f95cda6db1f3e23c48bbc4f`。规范 Release 恰有 33 个正常图片附件，正式索引已切换为其数字/类型 URL。

- [33 个实际下载校验](release-naming/download-check.json)：全部 HTTP 下载、字节数及 SHA-256 通过，无模拟响应。
- [远端元数据与附件 ID](release-naming/remote-metadata.json)：33 个附件均 uploaded，文件名集合、大小和摘要全部与真实回执一致。
- [首次上传中断记录](release-naming/upload-attempt-1.json)：成功 23 个后命令返回网络中断/无效返回错误。逐项核验 23 个后同批次续传剩余 10 个；原 23 个附件 ID 未变，没有覆盖或删除，不放宽断言。
- 正式索引远端核验 33 个通过；只读 index-release 重建与首次发布索引逐字节一致；真实 Release 资源浏览器烟测通过。
- [旧摘要回执发布阻断](release-naming/legacy-receipt-check.json)：仅允许读取和核验，旧回执用于新规范 Release 发布时在上传前拒绝，未生成候选。

兼容性修复：云端新增可选 source_release_tag，旧暂存包来源与新发布目标分开，旧调用未填源 Tag 时仍沿用目标 Tag。管理菜单同步传递，PowerShell 和下载步骤 Bash 语法检查通过。实际 main CI、云端复用及 Pages 验收在后续记录，未运行前不宣称通过。

旧联调 Release `gallery-002-acceptance-20261129` 保留为历史恢复来源；不删除附件、原始图包和旧 Tag。恢复正常图片旧地址可使用 `e980dfa` 中已经排除广告的索引，不能恢复 main 旧索引中的广告条目。
