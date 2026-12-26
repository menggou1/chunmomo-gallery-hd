# 106 视频专项验收（2026-12-26）

## 原包与处理

实际云端任务 `106-13d3393bf219038b40e29deb51044622807673b8d6e1310d1d6284d0f5a98f24` 此前为 paused，尝试 2 次。实际远端私有草稿状态、大小、SHA-256 核验后下载独立本地源包，大小 214708257 字节，SHA-256 `13d3393bf219038b40e29deb51044622807673b8d6e1310d1d6284d0f5a98f24`。首次密码无法读取加密目录；维护者提供正确密码后，从外层压缩包及两卷内层 7z 实际解包成功。密码未写入文件或报告。

原包含 10 个真实 MP4、1 张广告 JPEG 和 1 个来源 URL 文件。现有图片过滤规则准确排除广告，待复核数 0；10 个视频均保留。Windows FFmpeg 9.1（已核验发行资产 SHA-256）生成 H.264/AAC 可播放预览和 WebP 封面。实际准备及完整本地校验结果：10 个媒体、30 个附件。独立解包后逐个核对 10 个原视频的字节数与 SHA-256，原始源包摘要保持一致。

- 原视频为横向 960×720 或纵向 720×960 H.264，均含音频，时长 14.930 至 34.226 秒。所有预览 H.264、音轨存在，实测预览与原视频的容器时长毫秒数一致。
- 文件清单及摘要：`work/video-106-acceptance/source-integrity.json`、`work/video-106-acceptance/prepared/106/prepared/index.json`。
- 原始筛选报告：`work/video-106-acceptance/prepared/106/filter-report.json`。

## 实际浏览器

正常本地构建入口生成索引及站点。Edge 对实际 HTTP 服务中每个原视频与预览进行验收，播放预览真实返回 HTTP 206，10 段均实际推进时间、暂停、定位至 65% 并成功解码，10 个原件下载 HTTP 200 且摘要逐个匹配；320、390、1280 px 无横向溢出，页面脚本错误 0。首次测试中浏览器定位导致数个正常 Range 请求取消，本机 HTTP 服务打印了 ConnectionAbortedError；改为处理客户端主动关闭连接后完整重测通过，报告 `work/video-106-acceptance/browser-final.json`。favicon 请求 404。

真实 022 图片相册回归通过（35 张、105 附件本地校验，34 张展示，净化版实际下载 SHA-256 一致），普通单测 5 项通过，既有 002 源目录测试组缺少配置跳过。TypeScript、Python 编译、工作流语法和索引检查通过。

106 本地验收通过后移除了临时功能门禁。含正常图片及视频的同册代表性真实样本、其他视频容器仍待验收。


## 线上收尾

106 经正常队列入口恢复，第 3 次处理完成，状态为 `done`，无失败记录。索引写入 `ab96516c05f7218437be9b82be3437cc566a91e9`，首次部署及后续 `86abc05ecc725da1e12eace52494a672ef36063b` 部署均成功。远端核验了 106 的 30 个及 022 的 105 个 Release 附件，两个私有源包草稿回执再次通过核验。[队列运行](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/51908486364) · [首次 Pages 部署](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/51909351005) · [复验对应 CI](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/51916299508) · [复验对应 Pages](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/51916301131)。

首页首屏仅加载部分相册，首次验收按首页链接定位 106 超时。改用实际相册路由后，Edge 在 320、390、1280 px 验证 10 段真实预览播放、暂停和定位，10 个预览均返回 HTTP 206。10 个原视频下载全部完成，SHA-256 逐项匹配独立解包的原件。页面脚本错误 0。报告保存在 `work/video-106-acceptance/online-browser.json`。[线上 106](https://menggou1.github.io/chunmomo-gallery-hd/#album/106)。
