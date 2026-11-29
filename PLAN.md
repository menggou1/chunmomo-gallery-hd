# 开发计划

## 目标

独立高清图库以单册为处理单位，原图、预览和缩略图分开保存。总体资源容量和正式发布范围由仓库维护者安排。旧图库继续独立维护。

## 当前进度（2026-11-29）

本专题从远程 `main` 的 `73217d2` 开始。资源验收仅使用维护者指定的 002。操作路径见 [五分钟快速入门](docs/OPERATIONS.md#00-五分钟快速入门)。

| 功能 | 状态 |
| --- | --- |
| 路径、Python、GitHub CLI 和磁盘探测，PowerShell 菜单 | 已实现并在 Windows PowerShell 实测 |
| 7zAES 外层、内层分卷、图片目录、原图哈希、本地预览 | 002 实测通过 |
| Release 追加、核验和同册恢复 | 已实现，记录见下方 |
| 云端单册处理及候选索引合并 | 已实现，记录见下方 |
| 公开索引提交和 Pages 部署 | 由维护者发起，记录见下方 |
| 自动批量队列、暂存资源扫描管理、自动清理 | 尚未实现 |
| 输入的可公开范围、Release 创建、Git 提交、推送、部署及是否人工清理 | 由维护者选择和确认 |

## 验收方法

运行环境检查、002 资源回归、实际 Release 续传、云端候选索引生成与导入，再复核本地和公网页面。索引由程序依据回执生成。常规 Windows/Linux CI 不取图片，验证契约、脚本和站点构建。

## 验收记录

- Windows PowerShell 检测到 Python 3.11、安装依赖及 GitHub CLI 登录，打开菜单成功。
- 002 外层、内层分卷、目录三个输入得到相同的 12 张图片及各变体摘要，累计 36 个附件。12 项本地回归通过。
- 本地浏览器验证缩略图、按需预览、原件、键盘导航、错误提示正确。
- 远端首次发布限时中断时已上传 3 个附件，未写入索引。用同一批次和 Tag 续传，索引返回 `"phase": "indexed"`。三种变体共 `"verifiedAssets": 36`，只读重建与初次生成的索引哈希相同。 [联调 Release](https://github.com/menggou1/chunmomo-gallery-hd/releases/tag/gallery-002-acceptance-20261129)
- 常规 CI 的 Windows、Linux 检查通过。 [运行记录](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/46260951632)
- 云端候选索引与 Pages 的本轮验收结果在运行完成后记录。

[人工操作手册](docs/OPERATIONS.md) · [返回首页](README.md)
