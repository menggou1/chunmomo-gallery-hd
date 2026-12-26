# 图片元数据净化专项验收

## 实际样本

使用此前明确获准处理的 007、008 现有高清原件，ExifTool 13.71 在 Windows 对暂存副本定向清理。原件 SHA-256 在处理前后相同。两张图片均命中以下五个字段：EXIF `XPComment`、`XPKeywords`，IPTC `Keywords`，XMP `LastKeywordXMP`、`Subject`。Windows Shell 属性系统实际读取 `System.Keywords` 为 `孔雀海：kongque.org`、`System.Comment` 为 `kongque.org`；清理后的两张图对应属性均为空。

| 相册 | 原件 SHA-256 | 净化版 SHA-256 |
| --- | --- | --- |
| 007 | `1febeb427cffa38dfb246761300f29796eb785427bd5bcd9816cf93c77ea5f70` | `518298edc2378bf8e4292bf1c9cc6c33416cdf8afc1f74145ee5d59b8eeed7ca` |
| 008 | `cf6c318dc9af8dcfd1e258bf4260687c3fa822584050158c9f636e177cfdee51` | `102cd49a92c423320d43e88919853c01cca904b5743a06c3715bb8d797d5a7a3` |

两张图的编码数据 SHA-256、解码后的像素字节 SHA-256、嵌入缩略图内容及可读非目标 EXIF/IPTC/XMP/ICC 字段均通过前后比对。ExifTool 重新组织了元数据结构，包括 EXIF 排序、填充及缩略图偏移，IPTC 记录版本与摘要同步，以及旧 MicrosoftPhoto XMP 命名空间规范化；正常描述性字段保持一致。007、008、022、028、045 此前获准样本中的非空正常作者及版权字段未找到，待含此类字段的真实样本验收。PNG、WebP 与有命中值的多帧 MPO 仍待验收。

本机原始报告 `work/metadata-real-acceptance-5/{007,008}.json`，Windows 属性报告 `windows-properties.json`。前四轮真实副本处理依次因 IPTC 组定位、Windows 旧命名空间警告、IFD0 排序修正、过期 IPTC 摘要停止；保留各轮副本及原件。第五轮通过。

## 实际网页与附件请求

使用真实 007 首张图从正常 `make_photo` 入口生成三种附件，构建本地真实 HTTP 站点。Edge 390 px 实际加载相册索引、缩略图、预览和高清文件，相关请求均为 HTTP 200；点击 `下载高清（已净化）` 实际收到的文件 SHA-256 为上表 007 清理版摘要，无页面脚本错误，无横向溢出。favicon 请求 404。报告 `work/metadata-real-browser/browser.json`。未发布线上代码及附件。

## 历史首批只读扫描

| 相册 | 当前索引附件 | 命中 | 待人工复核 | 源包恢复凭据 |
| --- | ---: | ---: | ---: | --- |
| 002 | 11 | 11 | 0 | 云端任务登记未找到 002；旧联调 Release 查询返回 not found。待恢复原包凭据 |
| 022 | 35 | 34 | 0 | 远端草稿实际核验、独立本机 481720642 字节原包 SHA-256 `57142cb64b9c0b93df299b9279421d48fb0b510d75e97122e977bf5042996480` 与历史候选均匹配 |

扫描通过实际 HTTPS 下载每个高清附件并逐项比对索引大小及 SHA-256，报告 `work/metadata-002-scan.json`、`work/metadata-022-scan.json`。其余 103 本相册待扫描。022 索引包含 35 张，其中已有展示规则隐藏 1 张，修复保留其 ID 与展示规则。106 云端实际状态为 paused，attempts=2；未恢复任务。

本地普通单测 5 项通过，未设置明确批准的 002 原始目录配置，既有样本测试组跳过。Python 编译、pip check、管理工具 Check、TypeScript 检查和前端生成、105 本正式索引契约检查通过。未以模拟响应或合成图片进行资源验收。

## 022 历史修复批次

本地 `metadata-prepare-repair` 完整下载、校验并处理 35 张历史图片及 105 个附件，实际 `verify --batch 022` 返回 `verified: local, photos: 35, assets: 105`。34 张高清附件净化前后 SHA-256 不同，1 张无命中且字节不变。通过此前实际从原包处理得到的本地原件及必要的历史附件真实下载，逐张独立核对 35 张解码像素 SHA-256、编码数据与非目标字段。全部图片 ID、名称及序号一致，70 个预览/缩略图的大小、尺寸和 SHA-256 与历史索引相同，隐藏规则依旧有效。报告 `work/metadata-repair-022-acceptance/pixel-evidence.json`。本地批次回执 `work/metadata-repair-022/022/prepared/index.json`。

Edge 实际加载该批次站点，相册显示 34 张。首次 320/390 px 连续调整时立即断言失败，重新读取页面稳定布局后两种宽度均无溢出。实际高清下载 HTTP 200，下载 SHA-256 `9a2aeb1e12ca91c4711f3154406426a11a4b5cc012e72b9af9b3e6f8a82bb017` 与修复回执一致，页面脚本错误 0。报告 `work/metadata-repair-022-acceptance/browser.json`。原始压缩包及现有远端附件全部保留。

扫描时正式索引为 105 本；后续远端 main 三笔队列合并新增至 111 本。已实际核对 002、022 相册内容在新版本均保持一致，快进同步本地索引至 `5b6c23dc694103d39a48a5b4172e7f3062de3308` 后契约检查通过。原扫描索引按精确字节留存 `work/metadata-initial-index.json`，022 候选记录原相册指纹 `4a3be243b090b0d7218520a0ed20981583bc99d5e7ecff09a38be53e3959e1ca`，添加指纹后再次实测完整本地校验通过。当前其余 109 本尚未扫描。维护者已明确选择随混合媒体改造一并发布，022 本地批次保留，尚未创建新远端 Release 或应用公开索引。

106 本地专项验收通过后，022 的 `album-022-hd-v2` 新 Release 实际完成 105 个附件上传并按状态、字节数、SHA-256 和 URL 校验。`apply-index` 实测合入最新 117 本相册索引中的 022，其他 116 本内容逐项一致；旧 `album-022-hd-v1` 与私有原包保留。共同发布后实测 Pages 显示 34 张图片，Edge 下载首张净化版的 SHA-256 与索引一致，页面脚本错误 0。报告位于 `work/video-106-acceptance/online-022.json`。

## 独立历史修复机制

使用此前明确授权的真实历史附件。正式索引通过 GitHub API 读取，本轮基线为 `af366d68d1dea2e2d7b5945d9a14f21ed0fa6cd0`。没有使用合成样本或模拟网络响应。

- **002 无原包路径**。实际查验公开 Release 的 33 条附件记录，并通过 HTTPS 下载、核对大小及 SHA-256。11 张高清图全部命中，无人工复核项。第一次准备中途发生下载中断，已下载的 25 个历史附件保留，在后续运行中重新校验并续用。完整批次保留 33 个历史附件的独立本地副本并记录 `sourceArchive.status: unavailable`。11 张净化版的编码数据 SHA-256、解码像素、ICC 和非目标元数据前后比对通过。原媒体 ID、名称和序号、22 个预览及缩略图摘要和展示顺序一致。报告 `work/metadata-history-002/evidence.json`。
- **002 实际页面**。Edge 在 390 px 下通过本地 HTTP 加载相册接口、11 个缩略图和首张预览，相关请求均为 200，页面无脚本错误或横向溢出。点击高清下载收到 SHA-256 `c76e75165cdef1607d8985f1f57dcc24536022fc25029df46e9804996dbdb1c7`，与批次回执相同。favicon 请求 404。报告 `work/metadata-history-002/browser.json`。
- **106 无命中路径**。通过真实 API 和 HTTPS 完整校验 10 个视频的 30 个附件，图片净化命中数为 0。本地准备入口返回 `no_hits`，未生成修复批次。远端扫描也复用了 002 已核验的检查点。报告 `work/metadata-history-remote/checkpoint/result.json`。
- **022 有原包路径**。实际读取此前验收的原包，481720642 字节及 SHA-256 与既有记录一致。当前会话未配置该归档的解包密码，解包停在 `PasswordRequired`。用 022 历史发布附件的真实副本独立复测了新版 ExifTool 比对门禁，首张图命中 5 个字段并通过净化。当前 022 v2 完整下载扫描曾因网络中断，仍待复验。
- Python 编译、依赖检查、真实索引契约与真实进程锁单测（2 项）、TypeScript 检查及构建、actionlint 和差异空白检查通过。新工作流的实际 GitHub runner 写入、独立远端备份、远端续传、索引提交及 Pages 部署待上线验收。正式索引和既有 Release 保持本轮开始时的远端状态。
