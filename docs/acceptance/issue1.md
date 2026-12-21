# Issue #1 与相邻重复图片验收（2026-12-21）

## 真实草稿与队列

首次只读检查本地和云端持久任务。005、012、013 的云端状态为 done，007、008 为 paused。

| 相册 | 实际核验结果 |
| --- | --- |
| 005 | 原始草稿附件 811951648 为 starter，无摘要。retry-1 附件 812467534、retry-2 附件 812641364 均为 uploaded，512844530 字节且 SHA-256 匹配。优先验证并复用队列引用 retry-2，无回执时稳定选 retry-1。 |
| 012 | 既有回执 releaseId 464178847、assetId 815340134，记录 592126146 字节。实际 Release 查询返回 HTTP 404，完整历史草稿列表无匹配。 |
| 013 | 既有回执 releaseId 464271203、assetId 815722213，记录 390652498 字节。实际 Release 查询返回 HTTP 404，完整历史草稿列表无匹配。 |
| 007、008 | 私有草稿的附件状态、大小、SHA-256、归属均核验通过，实际原包下载通过，远端 paused 状态持续保留。 |

用实际本地 SQLite 快照及实际 GitHub API 执行 `tests.issue1_acceptance`。仅在快照内注入过时失败状态，005 无回执及带回执复用均通过，重复扫描选择一致，选中 007/008 未处理未选中的 005，远端 paused/done 同步通过，过期预算后全部任务内容保持不变。无源包上传、无远端任务状态变化。实际 starter 回执不通过核验，随后稳定选择 retry-1；两个并发客户端查询实际已登记身份均复用原登记，未创建新租约或上传。报告 `work/issue1-real-concurrent-reuse/report.json`。最终版本回归首轮 GitHub 网络中断（保留 `work/issue1-real-retry-regression-final/failure.json`），第二轮同一验收通过。另在实际队列快照中对 005、007、008、012、013 注入过时本地 failed，调用真实 retry 协调接口，远端队列前后完全一致，前三册分别同步 done/paused/paused，012、013 实际 HTTP 404 后保留并返回 deferred；报告 `work/issue1-real-retry-summary/report.json`。诊断 CLI 的 005 三个草稿及引用均正确。导入 CLI 对 005 现有登记返回 existing=true，保留原回执和 done。远端全量查找无尚未登记的完整草稿；维护者未能提供新的原包，首次上传、首次草稿导入、上传响应丢失后的补登记与实际跨数据库传输争用继续待验收。

Windows PowerShell 5.1.26100.8875 实测 Status 正常显示中文，管道重定向菜单可读取完整 JSON、显示完整任务 ID，编号 008 及 #5（007）重复暂停实际返回 paused，未改变原状态；无匹配编号提示正确。

## 真实图片

使用 007、008 现存草稿的完整原包下载并按回执 SHA-256 校验。第一次以相对工作路径调用内部 prepare，解包路径预检错误；使用正常 CLI 的绝对工作目录语义恢复后两册各通过 40 张图、120 个附件校验。首次失败状态保留在 `work/issue1-real-images/{007,008}/batch/state.json`，成功在 `work/issue1-real-images/verified/{007,008}`。

| 相册 / 文件 | 实际格式与尺寸 | 验收 |
| --- | --- | --- |
| 007 DSC07007.JPG | MPO，5168×3448，2 帧 | 首帧指纹及静态派生物，完整原件摘要一致 |
| 008 DSC06514.JPG | JPEG，8115×12166，1 帧 | 98,727,090 像素，1201×1800 预览，完整原件摘要一致 |

以两张真实目标原图单独重新生成所有变体，结果与完整图包处理回执逐项一致。008 单图指纹处理实测 Windows 进程峰值 1212620800 字节；两张目标图依次指纹与派生物处理峰值 1292562432 字节。两册本地实际 HTTP 页面均验证目标文件缩略图、预览和原图 HTTP 200 并成功解码，页面脚本错误 0。007 首轮因懒加载尚未收到目标缩略图导致断言失败，实际预览和 MPO 原图仍成功解码；改为等待真实缩略图解码后完整重跑通过，保留全部浏览器报告。默认像素上限 105000000，另按每像素 16 字节估计内存预算，默认 2048 MiB，配置上限受固定安全范围限制。维护者确认暂无获准的真实动画、损坏图像或扩展名与内容不符样本，该组待验收。

## 历史重复图片

维护者已明确授权九册公开预览的本地比对。逐册使用真实网络下载的预览及实际索引 SHA-256，九册均确认唯一第 18/19 张相邻候选，第 18 张含双点文件名及小面积画面变化。045 已有相同展示规则，本次新增其余八册原图摘要规则。

| 相册 | 展示张数 | 未明显变化像素比例（报告） |
| --- | ---: | ---: |
| 010 | 45 | 97.383% |
| 012 | 40 | 94.012% |
| 013 | 40 | 97.852% |
| 019 | 40 | 97.397% |
| 022 | 34 | 97.574% |
| 028 | 44 | 97.452% |
| 045 | 40 | 94.543% |
| 046 | 40 | 94.009% |
| 047 | 22 | 97.089% |

本地真实 HTTP 服务与 Edge 浏览器全部九册展示数量正确，每册首张缩略图和预览均实际加载并成功解码，页面脚本错误 0。实际索引网络请求 HTTP 200。报告位于 `work/issue1-overlays.json` 和 `work/issue1-overlay-browser.json`。源索引、原图、历史 Release 附件保留。远端修复工作流 [50741722870](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/50741722870) 对九册再次核对并成功派发 [CI 50741832984](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/50741832984) 与 [Pages 50741835645](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/50741835645)，均通过，提交 120eeb1。真实公网站点 Edge 浏览器再次验证九册，页面和索引 HTTP 200、展示张数与表格一致、每册首张缩略图及预览成功解码，脚本错误 0，报告 `work/issue1-pages-browser.json`。

## 本地工具链

普通 Python 单元测试 5 项通过，002 样本组因未配置样本目录跳过。pip check、actionlint、TypeScript 检查及编译通过，前端生成文件无内容变化。此前历史验收记录见 [自动化](automation.md)、[命名迁移](release-naming.md)、[前端复刻与内容过滤](ui-parity-resource-filter.md)。

新草稿导入工作流 [50741717817](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/50741717817) 的两次 runner 准备均失败，原因是无法解析新工作流中的 checkout v7 引用。CI、修复、Pages 使用的官方完整 v7 固定提交经 GitHub API 核对有效并实际成功。新工作流第一次调整时仅 setup-python 引用实际变更，运行 [50742409269](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/50742409269) 仍因原 checkout 引用在准备阶段失败。进一步确认新工作流原 checkout 引用抄写时缺少字符，现已核对 checkout 与 setup-python 的官方 v6 完整固定提交。远端 [50742625460](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/50742625460) 完成全部步骤，真实返回 existing=true、assetId=812641364、status=done，保留原登记。相同提交 9b83b25 的 [CI 50742614016](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/50742614016) 成功。

## 追加真实原包验收

维护者明确授权 022、028、045、046、047 现存私有草稿原包的本地处理。前三册实际下载并校验完整 SHA-256、解包、内容过滤、生成及验证全部附件；相邻过滤均将与线上展示规则同一摘要的 0018..jpg 排除，各保留原图摘要顺序逐项匹配线上展示索引。

| 相册 | 扫描 | 排除 | 保留 | 核验附件 |
| --- | ---: | ---: | ---: | ---: |
| 022 | 36 | 2 | 34 | 102 |
| 028 | 46 | 2 | 44 | 132 |
| 045 | 42 | 2 | 40 | 120 |

三册共 354 个附件通过校验。046 下载进行中时维护者要求核心验收成功即结束，当前零字节下载文件保留，047 尚未开始。其余四册 010、012、013、019 未发现现存原包草稿。完整工作结果和中止记录见 `work/issue1-real-overlay-archives/report.json`。本次仅执行实际原包下载及本地处理。

最终身份校验已按实际云端全量 48 项回执检查，草稿标记、相册编号及摘要 Tag 全部符合规范；`tests.issue1_acceptance` 的实际并发已登记复用、starter 拒绝、历史回执替代和预算回归再次通过，报告 `work/issue1-real-identity-check/report.json`。
