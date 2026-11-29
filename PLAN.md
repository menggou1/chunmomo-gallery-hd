# 开发计划

## 目标

独立高清图库以单册为处理单位，原图、预览和缩略图分开保存。总体资源容量和正式发布范围由仓库维护者安排。旧图库继续独立维护。

## 当前进度（2026-11-29）

管理工具专题从远程 `main` 的 `73217d2` 开始。以下状态依据维护者最新说明及远程记录修正；历史测试记录不得替代原始源文件验收。操作路径见 [五分钟快速入门](docs/OPERATIONS.md#00-五分钟快速入门)。

| 功能 | 状态 |
| --- | --- |
| 路径、Python、GitHub CLI 和磁盘探测，PowerShell 菜单 | 已实现并在 Windows PowerShell 实测 |
| 7zAES 外层、内层分卷、图片目录、原图哈希、本地预览 | 002 实测通过 |
| Release 追加、核验和同册恢复 | 002 实测通过 |
| 云端使用同仓库公开暂存包、仅处理或发布及候选索引合并 | 接口已实现；此前仅使用模型自行上传的测试归档，原始网盘压缩包未验收；最新运行失败 |
| 云端使用私有 HTTPS Secret 下载 | 已实现，本轮未联调 |
| 公开索引提交和 Pages 部署 | 002 实测通过，后续由维护者发起 |
| 自动批量队列、暂存资源扫描管理、自动清理 | 尚未实现 |
| 输入的可公开范围、Release 创建、Git 提交、推送、部署及是否人工清理 | 由维护者选择和确认 |

## 验收方法

运行环境检查、002 资源回归、实际 Release 续传、云端候选索引生成与导入，再复核本地和公网页面。索引由程序依据回执生成。常规 Windows/Linux CI 不取图片，验证契约、脚本和站点构建。

## 先前管理工具验收记录（历史报告，非原始网盘压缩包云端验收）

注意：维护者明确指出，远程联调归档由其他模型自行打包并上传，并非维护者上传的原始源文件。下列云端成功记录仅保留为历史接口测试证据，不计入原始源文件验收。

- 空白 Python 3.11 环境安装依赖成功，`pip check` 返回 `No broken requirements found.`。Windows PowerShell 菜单成功检测仓库、环境、GitHub CLI 登录和磁盘。修复菜单在输入重定向下的中文路径解码后，含中文密码文件路径的导入及复核通过。
- 002 外层、内层分卷、目录三个输入得到相同的 12 张图片及各变体摘要，累计 36 个附件。12 项本地回归通过。
- 本地浏览器验证缩略图、按需预览、原件、键盘导航、错误提示正确。
- 远端首次发布限时中断时已上传 3 个附件，未写入索引。用同一批次和 Tag 续传，索引返回 `"phase": "indexed"`。三种变体共 `"verifiedAssets": 36`，只读重建与初次生成的索引哈希相同。 [联调 Release](https://github.com/menggou1/chunmomo-gallery-hd/releases/tag/gallery-002-acceptance-20261129)
- 常规 CI 的 Windows、Linux 检查通过。 [运行记录](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/46260951632)
- 云端从公开暂存包重跑 002，复用已有附件，生成的候选索引与 Windows 结果逐字节一致。菜单导入后返回 `"applied": "002", "albums": 1, "verifiedAssets": 36`。Release 保留 36 个图片附件和 1 个联调归档，归档不计入图库索引。 [云端发布](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/46261852729)
- 同一公开暂存包走仅处理模式，处理与校验通过，发布及上传候选步骤跳过，产物数为 0。 [仅处理运行](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/46261897646)
- 发布索引经 PowerShell 部署菜单提交。Pages 构建与部署通过，公网浏览器看到 12 张图，首屏只请求缩略图，打开查看器和点击原图时才请求对应版本。Pages 上游 Action 的 Node.js 20 弃用提示未影响此次部署。 [部署记录](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/46261519151)

[人工操作手册](docs/OPERATIONS.md) · [返回首页](README.md)

## 旧版前端复刻与广告过滤专题

基线：远程 main `2b1b1c783afd27ef960d22a100d3c80a54d3862f`。独立分支：`feat/ui-parity-resource-filter`。旧版唯一 UI 基准固定在 `fae388cf00548cdc9e091e943cb34f2a6bda25a0`，旧仓库保持只读。测试使用维护者提供的真实 297.jpg、002，以及本次追加明确授权的 001；不发布测试样本或 001。

已实现：直接复用旧前端源码、CSS、交互和响应式断点，HD v1 数据适配，按需三版本切换；默认内容排除、多规则、SHA-256 人工决定、疑似阻断、过滤报告与索引残留检查。当前正式索引仅保留 002 的 11 张正常图片、33 个变体引用；此前的远程附件和历史版本未删除。旧含广告回执须重新处理。

实际验收：159 对完整 UI 截图差异总数 0；广告变体 4/4，58 张正常图误判 0；12 项既有回归通过。验收结果及像素明细见 [专题验收记录](docs/acceptance/ui-parity-resource-filter.md)。复跑见 [人工操作手册 13](docs/OPERATIONS.md#13-广告图片内容过滤) 和 [14](docs/OPERATIONS.md#14-前端逐像素验收)。专题分支随后已合入 main；最新远程 CI 与 Pages 部署成功，但未独立复算像素统计。

## Release 数字命名与自动相册名

本轮按维护者新要求实现：附件采用旧版序号和 original/preview/thumbnail 类型，同源三版本共用序号；新 Tag 使用 `album-<id>-hd-v<修订>`；相册名从实际最内层公共图片文件夹解析，手填 title 不再覆盖。002 资源已迁移至 `album-002-hd-v1`，33 个实际下载摘要均通过，最新 CI 和 Pages 部署已通过，保留旧联调 Release 为恢复来源。操作见 [手册 15](docs/OPERATIONS.md#15-release-命名规范与迁移)，实际上线结果另记录于验收文档。

本轮保留了成功 23 个附件后的首次中断记录，核验后续传完成；复用附件 ID 不变。云端源 Tag 与新规范目标 Tag 已分离，保持历史暂存包入口兼容。详见 [命名迁移验收](docs/acceptance/release-naming.md)。

## 最新状态修正（2026-11-29）

核查代码基线：`0b78ff634a1bc2d1282ce93f4ef25eebd572874c`。

- 维护者确认：尚未人工上传原始网盘压缩包。历史 Release `gallery-002-acceptance-20261129` 中的 `002-cloud-source.7z`（166,936,305 字节）由其他模型自行打包上传，不属于原始源文件；不得将其计为维护者上传进度或原始源文件验收证据。
- 原始网盘压缩包的云端下载、解包及端到端处理：未验收。原始源文件的人工上传尚未开始。
- 最新 [云端任务](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/46270613575) 下载及 SHA-256 核验成功，但 Prepare assets and receipt 失败；根因尚未确定，不得据此推断原始源包处理结果。
- 最新 [CI](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/46270570683) 和 [Pages 部署](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/46270814644) 成功；不等于云端源文件验收通过。
- 后续使用真实且明确获准使用的原始样本开展验收，不允许自行重打包替代真实输入后宣称原始格式通过。未经维护者明确同意不得自行创建或上传测试归档，不得删除已有远程附件。缺少样本时标记待验收。
- 自动批量队列、暂存扫描和自动清理仍未实现。本次仅修正计划和验收口径，不改变代码、索引或附件。
