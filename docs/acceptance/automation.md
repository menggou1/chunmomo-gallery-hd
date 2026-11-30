# 自动化及资源权限验收（2026-11-30）

基线为远程 main `783192c`，开发分支 `codex/full-pipeline-permissions`。原有操作手册本地修改保留。未修改旧图库、前端源码或既有图片登记，不重复像素专项。按维护者现有标识和授权登记执行，不质疑其正确性；本轮使用非公开验收模式，不能宣称公开端到端完成。

## 已获得实际证据

- 使用维护者指定的 `001.gz` 原始文件，未重打包：509,017,474字节，SHA-256 `fed6d45040b29089df93a139ea9ab025537f4264c4de2508b0f4fb7cb16cf985`，按签名识别为7z。
- 外包、原始 `.7z.001` 连续分卷及解压后目录，均生成完全相同的47张图片和141个变体回执；原件逐张比对实际源文件SHA-256，47/47一致。相册名自动解析为 `蠢沫沫 - NO.001 8.6死库水[47P-482.9M]`，自然排序、public标识及原图/预览/缩略图传递通过。[本地结果](automation/local-result.json)
- 实际扫描48张、排除广告1张、待确认0张、保留47张。实际压低资源预算导致解压失败，SQLite保留失败原因；重开队列后恢复成功。重复添加同一原包识别为同一任务。操作系统锁的跨连接互斥及真实子进程异常退出释放通过。[失败尝试](automation/failed-attempt.json)
- 私有候选索引生成、自然合并、重复合并不改变结果通过。候选只含本地URL，保留在忽略的工作目录；此结论不等同于公开附件候选合并验收。
- 实际本地HTTP服务及Edge 158.0.4370.45页面验收：47张照片、首屏仅请求缩略图，打开查看器/选择原图后真实加载对应版本，三个版本HTTP200，图片实际解码，页面脚本错误0。未拦截或伪造响应。[网络及浏览器证据](automation/browser.json)
- 12项契约/权限/锁测试通过。001 public可非公开处理但拒绝publish/archive；501/900/901/1000等编号对所有标识及操作均否决。隔离编号在读取源文件前被拒绝。既有002历史索引的契约仍有效，但公开权限检查明确拒绝，不篡改其来源。
- 两个并发写入者同时登记真实001，持久化任务恰为1个，另一个识别为重复，没有重置进度。[实际并发结果](automation/local-concurrency.json)。原始内层2卷登记为独立multipart队列，摘要读取所有原卷字节，不只哈希首卷；处理后队列类别保持独立，避免误上传分卷。[原卷登记](automation/original-volumes.json)
- pip check、TypeScript检查/重建、前端生成物无差异、Python编译、actionlint及git diff --check通过。未配置002样本环境的既有资源测试类跳过；没有把旧模拟发布测试计入本次真实验收。
- Windows PowerShell 5.1真实菜单及03/00输入通过，状态表中文正常；首次UTF-8无BOM解析失败后已修复。默认Playwright浏览器缺失的失败保留于work，指定真实安装Edge后验收通过。

## 远端验收状态

001真实原包已上传至非公开草稿，GitHub返回uploaded、509,017,474字节及匹配的SHA-256，持久化队列登记成功。[远端回执](automation/remote-upload.json)。公开索引未改，未发布001图片，未删除源文件、草稿或历史附件。

已真实确认创建的暂存Release为draft。匿名API访问测试返回403，未据此推断通过私密性测试，也未换账户/接口绕过限流。后续仍需最终附件大小/摘要及实际下载核验。

真实云端队列CAS验收已通过：使用001真实任务元数据，第一个写入保留，第二个旧blob SHA写入真实返回HTTP409，重新读取后合并恢复成功，没有伪造响应。[实际CAS报告](automation/remote-cas.json)

真实GitHub托管runner验收通过：从私有草稿实际下载001，核验整包SHA-256后解密、过滤、生成47张/141附件。回执总摘要 `db5d3f3306bab1fe6fca1befb2ec7e2ee27c77d341b28086ca1300c65c32121b` 与Windows本地完全相同，public标识正确传递，状态completed_private。[云端结果](automation/cloud-result.json) · [实际运行46331788435](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/46331788435)。该运行在代码提交 `27733be454a5ccaa57a040951862c0691201fccb` 上，Windows、Ubuntu及真实private-acceptance三个任务均成功；公开发布步骤未执行。

上传后生产queue.yml触发实际返回HTTP404，因为新工作流尚未进入main，任务和原包均保留。随后从开发分支实际触发已有verify.yml的非公开验收完成处理，不要求维护者重新上传。程序已将触发失败独立保存在SQLite metadata.dispatch，并通过同一真实404重新验证持久化结果，不将触发失败记为原包上传失败。[触发失败](automation/dispatch-failure.json)

本机实际恢复核验也已通过：从保留草稿认证下载完整509,017,474字节，整包SHA-256与原件一致；核验临时副本自动回收，本地001原包仍存在且摘要不变，deleted=false。[恢复来源证据](automation/recovery-check.json)。源文件、远端草稿及历史附件均未删除；真实确认删除及删除后恢复未执行。

功能代码提交 `8bb60077bf2595e530dacd0c56304cf5f3caf0d3` 的Windows/Ubuntu CI均通过。[CI46332431934](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/46332431934)。已验收提交 `2fd5f13934e9b8632a63d2a1431897173b36517e` 随后快进main，main上的Windows/Ubuntu CI也均通过。[main CI46333175789](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/46333175789)。未创建PR、未部署Pages；现有前端、公开索引与001–487登记行保持原样。恢复核验JSON中的main值是核验时的历史快照，后续仅推进程序及文档。

main启用后，通过正常queue retry入口实际触发queue.yml，HTTP404已解除，metadata.dispatch变为dispatched。运行46333181483成功，001维持completed_private、云端处理尝试次数仍为1，未重复上传或处理，公开发布仍未启用。[main启用证据](automation/main-activation.json) · [实际队列运行](https://github.com/menggou1/chunmomo-gallery-hd/actions/runs/46333181483)。后续文档收尾提交及其CI见最终交付报告；不把复用旧任务或文档更新当作重新运行资源验收。

## 公开验收及仍待验证

- 当前独立运行记录仅启用本地和非公开验收，公开范围未启用（scope为空、redistributionVerified=false），这是本轮程序运行范围，不是对维护者既有授权正确性的评价。公开Release、真实公开候选合并及Pages部署均待验收。
- 现有002公开索引仍为third_party_leakage，且与001–487 public登记不一致；新门禁阻止后续公开合并/部署。维护者需依法处理历史许可记录，程序不自动改标识或清理历史附件。
- authorized/synthetic/public的公开发布正向路径本轮未执行，仍待实际验收；不创建测试授权记录或合成资源补测，synthetic枚举不解除项目的禁止合成测试约束。
- 未触发真实GitHub429/secondary rate limit，不声称实际平台限流恢复通过；只验证策略契约，保留服务端等待时间。
- 未提供达到2GiB的获准原包，超限原包处理待真实样本；已提供隔离队列及原包本地处理入口，没有配置外部存储，不声称超限云端处理完成。
- 安全清理检查及单文件确认删除入口已实现；本轮没有执行删除001或任何历史资源，真实删除与恢复验收待维护者确认。
- main上的日常队列主动触发及持久任务复用已通过。每半小时的自然cron tick没有等待观察，不把workflow_dispatch当作已验证的cron触发。
- 原生文件选择器的实际多选、真实多册批量上传没有另行验收；本轮实际资源仅001，不用复制包或合成册号补测。
