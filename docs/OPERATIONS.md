# 人工操作手册

## 队列概览、诊断与规模

菜单 **03** 显示总数、各状态数量及按本地登记顺序最近 10 项。输入 `S` 和状态代码（例如 `done` 或 `failed`）筛选，`A` 输入相册编号，`P` 查看全部；结果按登记顺序倒序，每页 20 条，`N`/`B` 翻页或输入页码，回车返回。无匹配时显示 0 条。菜单 **07** 显示当前 main、最新 CI、最新 Pages 和未完成部署；菜单 **04** 可通过任务 ID 暂停或恢复。菜单 **10** 的 1/2 分别输出完整本地或云端 JSON，含历史和回执，请妥善保管输出。

```powershell
.\manage.ps1 -Action Status
$py = '.\.gallery\venv\Scripts\python.exe'
& $py -m gallery_hd queue status
& $py -m gallery_hd queue cloud-status
# 需要重试时才运行：会重排失败任务并触发云端队列
& $py -m gallery_hd queue retry --summary
```

`Status` 预期显示统计和最近任务并退出；status 和 cloud-status CLI 命令仍输出完整 JSON，适合原有自动化。retry 的 `--summary` 额外返回本次重试的本地及云端任务；不加该参数保留原接口。若重试失败，按错误和等待期处理后再次运行，原任务及回执保留。菜单 03 的云端同步失败时显示本地进度，检查网络、GitHub 登录和权限后重试；诊断命令失败时保留原有队列及回执。Actions 队列工作流使用 `queue cloud --summary`，仅显示本次变化和失败详情；原有不带该选项的命令保持完整 JSON。需要在 PowerShell 手动使用时：

```powershell
& $py -m gallery_hd --max-write-gib 32 --max-seconds 3300 queue cloud --summary
```

该命令会实际处理并可能发布已获准的待处理任务，成功预期显示任务变化数量；失败先查看原因、保留原包和队列，按限流等待期恢复后使用菜单 05 重试，不要删除历史。`publicAcceptance=accepted` 表示索引已提交，不表示 Pages 部署已成功；部署结果以菜单 07 的实际工作流为准。

2026-11-30 实测云端队列 3 项、4583 字节，本机 SQLite 32768 字节；仅按当前平均值粗估 500 项云端 JSON 约 0.76 MB，回执、失败记录和部署次数会改变此值，并非容量保证。每次云端变更整份读取及 CAS 写回，正常至少一次分支查询、一次队列读取、一次写入，冲突最多重试四次；较大文件可能增加 blob 请求。状态查询还请求 main、CI、Pages，并按不同待完成部署目标查询 Pages；同目标复用一次查询。本地同步逐条检查，仅变化时写入，上传进度约每秒写入。请求量与状态变更次数、附件上传和部署次数相关，不能仅由册数确定；建议观察实际队列大小、GitHub 限流和运行耗时，达到瓶颈再决定存储调整。未创建数百册数据进行压力测试。

## 日常操作（当前入口）

1. 下载保持原文件名的源压缩包，例如 `001.gz`。不要改标识、编号或重打包。
2. 打开本仓库的 `manage.ps1`，选 **01 上传源压缩包**，在现有文件选择器中选择文件；多册选 **02 批量上传**。程序展示文件名、完整路径和文件名编号参考，随后要求手动输入实际相册编号。输入 `35` 会规范为 `035`；参考编号不同时，必须先核实真实资源身份并明确确认。不得通过改编号规避编号否决、保留区或隔离区限制。
3. 程序按确认编号读取来源登记及独立许可记录。记录完整时跳过许可询问；缺失或不完整时，依次以 `0`/`1` 输入四个布尔字段、以数字输入 `scope`、手动填写真实 `evidence` 和 `reviewer`，最后检查汇总并选择 `1` 保存、`0` 取消或 `2` 重新编辑。保存先做 Schema 和编号/来源检查，再以远端文件 SHA 同步；只有同步成功且 `stage` 权限通过，才加入原上传队列。无效输入只重问当前项。
4. 程序检查大小及磁盘、计算 SHA-256、上传非公开草稿、核验并登记队列。
5. 从 **03 队列概览与查询** 确认源包已远端核验且状态为 `queued` 或后续状态。上传进度显示字节数和 bytesPerSecond。`failed`、`blocked`、`oversize`、`multipart` 均不能视为上传成功。队列登记成功但触发失败时，任务仍保留，自动调度或 **05** 可恢复。
6. 从 **08 磁盘空间及安全清理** 选列表序号，程序实际下载保留的远端原包并核验其可恢复性，再明确确认仅删除那个下载副本。保留的远端原包是独立恢复来源，无须另复制本地备份；核验失败就保留下载文件。不要删除原始资料目录或历史附件。继续下载下一册。

```powershell
Set-Location 'D:\document\projects\chunmomo-gallery-hd'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1
```

常规操作不需要逐册创建 Release、填 Actions 参数、计算摘要、取 Artifact 或合并索引。获准公开的任务由云端自动处理、核验、合并并集中部署；未启用公开运行范围的任务完成非公开处理。按维护者已有登记使用，来源标识与实际许可范围分别管理，不能靠点菜单改变范围。保存许可记录只同步维护者实际填写的依据，不代表程序独立核实权利人许可。本轮001采用非公开验收模式；历史002仍有索引标识迁移冲突，后续公开部署会被阻止。新工作流现已进入main，正常重试入口实际触发成功；这不等同于公开发布或Pages验收。验收结果见 [专题记录](acceptance/automation.md)。

| 菜单 | 用途与恢复 |
| --- | --- |
| 01 上传源压缩包 | 逐文件确认实际编号；缺少许可记录时数字交互登记，失败保留输入及原包 |
| 02 批量上传 | 多选，每个文件独立确认编号；取消当前文件后继续下一项，同编号同摘要复用任务 |
| 03 查看全部任务进度 | 本地持久化状态；重开工具不丢任务 |
| 04 云端队列管理 | 同步云端状态，选P/R及列表序号暂停/恢复未领取任务 |
| 05 重试失败任务 | 仅重试等待期已到的任务；不绕过限流 |
| 06 超大压缩包处理 | 查看超限及原始分卷队列，选择密码文件后本地处理，不分割规避限制 |
| 07 索引与部署状态 | 显示许可阻断、索引提交及部署派发状态；dispatched 不等于部署成功 |
| 08 磁盘空间及安全清理 | 自动核验远端独立恢复来源，再逐文件确认；本轮不清理001 |
| 09 操作手册 / 00 退出 | 打开本文件 / 退出，队列保留 |

## 一次性设置与许可登记

需要 Python 3.11、GitHub CLI 已登录，首次启动会创建项目虚拟环境。云端代码须进入 main，`gallery-publish` 环境需要 `ARCHIVE_PASSWORD` Secret，密码只在本地文件或 Secret 中保存。环境审批如已配置仍由维护者完成，不绕过。队列分支和草稿由程序创建；仓库需允许 Actions 写 contents/actions，受保护 main 不允许写入时保留候选并报告失败，不绕过保护。

`docs/RESOURCES.md` 的001–487 public登记保持原样。`catalog/permissions.json` 是独立记录：`evidence` 记可核实依据，`reviewer` 记核实人，`processingAllowed`/`privateUploadAllowed` 分别控制本地处理及非公开暂存。public/authorized 的 `redistributionVerified` 只能在核实相应公开再分发许可后设为 true；`scope` 明确 `original`、`preview`、`thumbnail`，公开原包还需 `archive`；authorized/synthetic 需 `maintainerApproved=true`，synthetic 仍不得用作本项目测试数据。不得填写虚构许可或因改标识扩大范围。任何编号 denied=true 均否决；501–900保留，901以上禁止修改/公开。

菜单交互只在许可记录缺失或不完整时出现；完整记录不会重复询问。布尔字段按 `processingAllowed`、`privateUploadAllowed`、`redistributionVerified`、`maintainerApproved` 顺序输入 `0`（否）或 `1`（是）。`scope` 输入 `0`（无公开范围）、`1`（original）、`2`（preview）、`3`（thumbnail）、`4`（archive），可输入 `123` 或 `1 2 3`，会去重；`0` 不可和其他选项混用。`evidence` 和 `reviewer` 均须人工填写，程序不会代写许可理由；`evidence` 只要求非空，`reviewer` 须包含文字。确认时输入 `1` 保存、`0` 取消当前文件、`2` 重新编辑。批量任务取消单个文件后会继续下一项。

### 已实现：交互许可状态及保存 CLI

这些命令是菜单的诊断/恢复入口，不增加菜单。仅使用已核实、适用于所选相册的真实信息；不要复制下例中的布尔值或范围作为实际许可判断。许可 JSON 通过 UTF-8 标准输入传递，不将依据文本暴露在进程参数中。`permission-save` 需要 GitHub CLI 已登录且仓库允许写 `main`。

```powershell
Set-Location 'D:\document\projects\chunmomo-gallery-hd'
$py = '.gallery/venv/Scripts/python.exe'
$OutputEncoding = [Text.UTF8Encoding]::new($false)
$album = Read-Host '实际相册编号'
$referenceAlbum = Read-Host '文件名提取的参考编号'
if ($album -ne $referenceAlbum) {
    if ((Read-Host '已核实真实资源身份且非为规避编号权限？输入 1 确认') -ne '1') { throw '已取消，不保存许可记录。' }
    $identityArgs = @('--confirm-identity')
} else { $identityArgs = @() }
& $py -m gallery_hd permission-get --album $album --reference-album $referenceAlbum
# 仅在菜单报告记录缺失/不完整时使用下列保存命令；各值须由维护者依实际许可核实后填写。
$processingAllowed = Read-Host 'processingAllowed：0 或 1'
$privateUploadAllowed = Read-Host 'privateUploadAllowed：0 或 1'
$redistributionVerified = Read-Host 'redistributionVerified：0 或 1'
$maintainerApproved = Read-Host 'maintainerApproved：0 或 1'
$scope = Read-Host 'scope：0、123 或 1 2 3 等数字输入'
$evidence = Read-Host '实际许可依据'
$reviewer = Read-Host '核实人员'
$permissionInput = @{
    processingAllowed = ($processingAllowed -eq '1')
    privateUploadAllowed = ($privateUploadAllowed -eq '1')
    redistributionVerified = ($redistributionVerified -eq '1')
    maintainerApproved = ($maintainerApproved -eq '1')
    scope = $scope
    evidence = $evidence
    reviewer = $reviewer
} | ConvertTo-Json -Compress
$permissionInput | & $py -m gallery_hd permission-save --album $album `
  --reference-album $referenceAlbum --input-stdin @identityArgs
```

完整记录的预期状态输出形如 `{"album":"001","label":"public","complete":true}`；保存同步成功输出 `{"album":"...","label":"...","saved":true,"synced":true}`。若输入无效，命令会返回错误且不覆盖记录；菜单会重问当前字段。远端 SHA 冲突会重读最新记录并最多重试四次，保留其他相册配置；同一相册被并发修改、远端来源标识变化或本地/远端已有差异时会停止，不强行覆盖。网络恢复且远端该相册未被另行修改后，可使用保留的原输入重试菜单保存；若提示并发变更，先检查 `catalog/permissions.json` 和来源登记，确认真实许可后再重新录入。保存后但本地写入失败时，使用相同输入重试是安全的；远端已是相同记录时按幂等同步本地副本。

不公开测试无需公开许可，但仍须有真实样本和相应处理授权；本轮仅登记维护者明确提供的001。其余册即使登记 public，没有独立依据也会拒绝。历史002的 third_party_leakage 索引既不被自动重标记，也不被删除；维护者必须依法审查历史记录，才能解除后续公开门禁。程序不把此次登记当成实际权利核实。

## 附录 A：当前已实现命令、预期结果及恢复

以下均从本仓库 Windows PowerShell 执行；`$py` 和 `$job` 仅在当前会话使用，不含密码。`--work`、预算、数据库路径是高级参数，菜单日常操作自动选择。

```powershell
$py = '.gallery/venv/Scripts/python.exe'
$source = 'D:\Downloads\baidunetdisk\chunmomo\001.gz'
$passwordFile = 'D:\Downloads\baidunetdisk\chunmomo\解压码.txt'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Install
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Check
& $py -m gallery_hd permission-audit
& $py -m gallery_hd permission-check --album 001 --source-label public --operation process
& $py -m gallery_hd --max-seconds 3600 queue add $source
& $py -m gallery_hd --max-seconds 3600 queue upload
& $py -m gallery_hd queue status
& $py -m gallery_hd queue cloud-status
& $py -m gallery_hd queue retry
& $py -m gallery_hd queue disk
```

`Install` 预期 pip check 无冲突，`Check` 显示容量及权限审查；依赖安装失败恢复网络后重复 Install，不删除已有环境。`permission-audit` 显示阻断原因；001 process 通过，publish/ archive 在许可不足时退出1。`add` 返回实际摘要和 duplicate；upload 显示进度，远端回执后 queued。若此后工作流触发失败，metadata.dispatch持久化原因，不能把它误报为源包上传失败或重新上传原包。新queue.yml尚未进入main时404属于初始化阻断；保留队列，代码上线后由调度或05恢复。上传中断重跑会复用已核验附件；单附件不支持字节续传，未完成附件保留并新建非公开重试位置。API 403/429 时按 Retry-After 或 reset 等待，05/ retry 不提前解除等待期。未知编号/标识、许可不足、同名摘要冲突均停止并保留原件。

状态：`registered`→`uploading`→`staged`（远端核验）→`queued`→`processing`→`completed_private`，或获准公开后 `pending_index`→`done`。真正许可补齐并进入main后，调度可自动继续已有非公开任务，无须再次上传或逐册批准。失败为 failed（记录原因、尝试次数及 retryAfter），拒绝登记的原因也保存在本地。运行中云端任务有两小时租约；Actions 硬超时一小时，到期后调度恢复。paused 不领取。prepared 是本地生成完成，不表示已公开。SQLite 为 `.gallery/queue.sqlite3`，处理物位于 `work/<编号-摘要>/<编号>`；备份工作区时连同队列文件保存，运行中不要移动/删除。云端元数据及候选在 gallery-queue 分支，有 Git 历史；不复制本地路径、签名链接或 Secrets。

```powershell
# 用本地队列处理真实原包；密码从文件读取而非命令行内容。
& $py -m gallery_hd --max-write-gib 16 --max-seconds 3600 queue local --password-file $passwordFile
$tasks = (& $py -m gallery_hd queue status | ConvertFrom-Json).tasks
$job = ($tasks | Where-Object album -eq '001' | Select-Object -First 1).id
# 未领取、未完成的云端任务才可暂停/恢复；恢复不提前解除限流。
& $py -m gallery_hd queue pause --job $job
& $py -m gallery_hd queue resume --job $job
# 本地预览，工作根由真实任务ID决定；输出须是未占用目录。
& $py -m gallery_hd --work "work/$job" build --batch 001 --output dist/review-001
& $py -m http.server 8000 --bind 127.0.0.1 --directory dist/review-001
```

local 预期 `verified:local, assets:141`（真实001），失败时保持源文件和失败报告，修复磁盘/密码后重跑；prepared 存在时复核后复用。原始分卷摘要覆盖全部卷的连续字节，处理后仍保持独立队列，不将首卷误当完整源包上传。不能将不同源强行复用旧工作目录。暂停/恢复输出任务状态，已领取或不存在时退出1并保持原状态。预览输出目录冲突换新名称；浏览器打开 http://127.0.0.1:8000/ ，Ctrl+C结束服务。没有合规外部存储时，超限文件仅能在本机处理，云端验收待配置，不自动切割源包。

```powershell
# 默认实际下载保留的远端原包验证独立恢复来源；仅检查，不删除。
& $py -m gallery_hd --max-seconds 3600 queue cleanup-check --job $job
# 只有维护者核实证据并决定删除下载副本时才执行；必须逐任务明确确认。
$confirm = Read-Host '确认删除该下载副本时输入完整任务ID，否则取消'
if ($confirm -ceq $job) {
    & $py -m gallery_hd --max-seconds 3600 queue cleanup --job $job --confirm $confirm
}
# 也支持维护者提供另一份真实独立恢复文件（可选，不是日常必填参数）。
$recovery = Read-Host '可选的独立恢复文件完整路径'
if ($recovery) { & $py -m gallery_hd --max-seconds 3600 queue cleanup-check --job $job --recovery $recovery }
# 需要恢复已清理的下载副本时，自动下载保留的远端原包到原路径并核验；不覆盖不同内容。
& $py -m gallery_hd --max-seconds 3600 queue restore --job $job
```

check 预期 remoteVerified=true, deleted=false，默认恢复证据还须 actualDownloadVerified=true；cleanup 再次核验后才 deleted=true，仅删除登记的下载文件。程序临时下载的核验副本自动回收，远端原包保留。源文件变化、恢复文件相同/硬链接、摘要不一致、远端缺失均拒绝清理。restore预期 restored=001, overwritten=false，网络失败保留失败文件，不能覆盖不同摘要；确认失败文件是程序新产生的下载临时副本后由维护者处理，原包保持在远端。也可从指定独立文件复制回原下载路径（先确认目标不存在）；重新 add 会按真实摘要识别原任务。程序不删除原回执、草稿、Release、Tag或历史版本。本轮没有执行删除验收。

```powershell
# 高级云端诊断；常规操作无需执行。private-only绝不发布或合并。
& $py -m gallery_hd --max-write-gib 16 --max-seconds 3300 queue cloud --private-only
# 以下只供获准公开的自动工作流恢复；仍执行完整许可、远端及并发门禁。
& $py -m gallery_hd --max-seconds 3300 queue finalize
& $py -m gallery_hd --max-seconds 600 queue deploy-check
& $py -m gallery_hd build --review --output dist/historical-review
```

cloud 预期 completed_private 或按许可 pending_index；finalize 在全部索引许可及附件核验成功后提交 main 并集中派发 CI/Pages，受保护分支或许可阻断会停止、保留候选，不强推。deploy-check 只能在 Pages 内取得 GITHUB_SHA，等待同一 main SHA 的真实 CI；本地调用退出1是预期。review 仅生成本地历史索引审查站点，不能作为部署许可。dispatched 仅表示调用成功，需看实际 CI/Pages 结果；失败保留队列 outbox 和运行日志，维护者解决阻断后恢复。

真实验收复跑（不得缺样本时造替代包；输出选新目录）：

```powershell
$env:PYTHONUTF8 = '1'
& $py -m unittest tests.test_permissions tests.test_pipeline.ContractTest -v
& $py -m tests.automation_acceptance --source-root 'D:\Downloads\baidunetdisk\chunmomo' --output work/automation-001-new
# 使用前述真实001本地构建，检查实际页面及HTTP三版本（不重跑像素专项）。
& $py -m tests.automation_browser --site-root dist/review-001 --report work/automation-browser-new.json --browser-executable 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
# 使用本机真实001任务，对远端队列执行真实并发写入冲突及恢复验收。
& $py -m tests.remote_queue_acceptance --report work/automation-cas-new.json
```

预期外层/原始分卷/源目录结果一致，47张/141附件，48扫/1排除，实际预算失败后恢复、重复检测及私有候选合并通过。浏览器预期 passed=true、threeVersionsHTTP200=true；需要 requirements-test.txt 中的 Playwright，找不到默认浏览器时可指定已安装 Edge/Chromium，路径无效先核实后换新报告重试，不模拟请求。远端CAS测试预期 staleWriterHTTP=409、CASRecovery=true，写入的仅为真实001任务的诊断元数据；网络/权限失败保留队列历史，恢复后换新报告重跑。公开候选及部署仍待许可，不能由私有合并结论推断。失败时保存 failed-attempt.json、result及原始回执，用新的输出目录复跑，不删除证据、不重跑既有像素专项。

## 附录 B：先前专项操作记录（历史命令）

下文保留旧版人工操作与验收记录以供追溯。菜单号、手动 Release/Artifact 流程及旧 third_party_leakage 示例已经被当前入口替代；新权限会拒绝旧公开示例，不应直接执行。当前入口和命令以本手册首页及附录A为准。原有002扁平包拒绝说明继续保留。

[项目首页](../README.md) · [开发进度](../PLAN.md) · [在线图库](https://menggou1.github.io/chunmomo-gallery-hd/)

## 目录

- [00 五分钟快速入门](#00-五分钟快速入门)
- [01 首次安装与环境配置](#01-首次安装与环境配置)
- [02 启动管理工具](#02-启动管理工具)
- [03 单册 002 的完整导入演示](#03-单册-002-的完整导入演示)
- [04 Release 管理功能及接口说明](#04-release-管理功能及接口说明)
- [05 云端处理功能及状态说明](#05-云端处理功能及状态说明)
- [06 索引如何生成、更新与校验](#06-索引如何生成更新与校验)
- [07 本地网页预览](#07-本地网页预览)
- [08 GitHub Pages 部署](#08-github-pages-部署)
- [09 查看当前进度](#09-查看当前进度)
- [10 中断、失败与恢复](#10-中断失败与恢复)
- [11 安全清理与磁盘管理](#11-安全清理与磁盘管理)
- [12 常见问题](#12-常见问题)
- [13 广告图片内容过滤](#13-广告图片内容过滤)
- [14 前端逐像素验收](#14-前端逐像素验收)
- [15 Release 命名规范与迁移](#15-release-命名规范与迁移)
- [附录 完整 CLI 命令参考](#附录-完整-cli-命令参考)

## 00 五分钟快速入门

**何时与位置**　第一次接手时，从 Windows PowerShell 进入本仓库。下文命令都从这个目录开始，示例路径按实际位置修改。

```powershell
Set-Location 'D:\document\projects\chunmomo-gallery-hd'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1
```

**屏幕上怎么操作**　选 `1` 看检查结果。环境未初始化时选 `2`；已有 002 时选 `3` 导入并核验；选 `9` 输入 `002` 看本地网页。管理工具只为当前 PowerShell 子进程设置执行策略。

**流程关系**

| 步骤 | 保存在哪里 | 完成后能做什么 |
| --- | --- | --- |
| 处理 002 | 本机 `work/002/prepared` | 立即预览，或进入公开发布 |
| 写入 Release | GitHub 上的附件清单 | 下载单个文件，通过地址、字节数和哈希校验 |
| 生成索引 | `catalog/index.json` | 页面据此查找每张图的三个版本 |
| 提交、推送 | GitHub 仓库 `main` | Actions 能读取该版本的索引 |
| 部署 Pages | 公开网站 | 浏览器读取已部署索引与 Release 图片 |

**成功与恢复**　看到 `"verified": "local"` 就可以本地预览。首次安装、网络下载和大图处理可能超过五分钟。检查失败时先解决工具路径或磁盘提示。需要发布时仍须由维护者确定图片授权和公开范围。

**下一步**　缺工具读 [01](#01-首次安装与环境配置)，工具已就绪读 [03](#03-单册-002-的完整导入演示)。

## 01 首次安装与环境配置

**何时与位置**　新电脑或检查项缺失时。从 Windows PowerShell 开始。安装 [Python 3.11](https://www.python.org/downloads/)、[Git for Windows](https://git-scm.com/download/win) 和 [GitHub CLI](https://cli.github.com/)。安装后重新打开 PowerShell。

```powershell
# 初次获取仓库时，在准备保存项目的父目录运行
git clone https://github.com/menggou1/chunmomo-gallery-hd.git
# 已有本仓库可直接进入，路径按实际位置修改
Set-Location 'D:\document\projects\chunmomo-gallery-hd'
git --version
py -3.11 --version
if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
    $env:Path = "${env:ProgramFiles}\GitHub CLI;$env:Path"
}
gh --version
gh auth status --hostname github.com
# 如果尚未登录再运行以下命令
gh auth login --hostname github.com --web
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1
```

**按钮和参数**　`--web` 会让 CLI 给出浏览器登录指引。登录成功后管理工具选 `2`，它在本仓库的 `.gallery/venv` 创建独立 Python 环境并安装依赖。虚拟环境是一套仅供本项目使用的 Python 及库。

**成功与恢复**　选 `1` 应显示 Python 3.11、项目依赖可用、GitHub CLI 已登录和磁盘余量。依赖安装中断可重选 `2`。仅在本地处理时，GitHub 登录可稍后完成。找不到 `py` 时检查 Python 安装器的 Launcher 选项，或确认 `python.exe` 是 3.11。

**下一步**　[02 启动管理工具](#02-启动管理工具)。

## 02 启动管理工具

**何时与位置**　每天维护时，从本仓库打开 Windows PowerShell。脚本以自身所在的目录为工作目录，也可以用绝对路径从别处启动。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1
# 只检查环境或查看默认 work 目录中的批次，不进入菜单
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Check
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Status
```

**按钮和参数**　输入菜单编号回车。`3` 导入，`4` 看本地进度，`5` 管理 Release，`6` 重验本地附件，`7` 生成或恢复索引，`8` 校验索引，`9` 预览，`10` 看 GitHub 运行，`11` 提交云端任务，`12` 部署，`0` 退出。

**成功与恢复**　开头应列出仓库目录和环境。某项操作失败时菜单会保留错误并返回选择。如果图形界面无法启动，确认 PowerShell 能运行脚本，或用[附录 CLI](#附录-完整-cli-命令参考)。

**下一步**　[03 导入 002](#03-单册-002-的完整导入演示)。

## 03 单册 002 的完整导入演示

**何时与位置**　拿到维护者指定的 002 后，从本仓库打开 PowerShell。首选外层 `002.gz`，若已解包，也可用同册的图片目录或 `.7z.001` 首卷。

**按钮和参数**　菜单选 `3`，依次输入外层文件的完整路径、批次 `002`（相册名自动解析）、来源 `third_party_leakage`、写入上限 `4` GiB 和密码文件路径。菜单在源文件旁找到 `解压码.txt` 时，可直接回车使用该文件。密码文件保持在样本目录。退出菜单后也可执行以下命令。

```powershell
$py = '.gallery/venv/Scripts/python.exe'
$sample = 'D:\Downloads\baidunetdisk\chunmomo'
& $py -m gallery_hd prepare "$sample\002.gz" --batch 002 --source-label third_party_leakage --password-file "$sample\解压码.txt"
& $py -m gallery_hd verify --batch 002
```

**成功与恢复**　`prepare` 返回 `"prepared": true, "photos": 11`，`verify` 返回 `"verified": "local", "assets": 33`。这 33 个附件是 11 张图片的原图、预览和缩略图。密码、分卷或容量错误读 [10](#10-中断失败与恢复)。已有完整回执时选 `6` 即可复核。

**下一步**　只想查看读 [07](#07-本地网页预览)。准备公开读 [04](#04-release-管理功能及接口说明)。

## 04 Release 管理功能及接口说明

**何时与位置**　准备给本册的图片提供公开下载地址时，从仓库打开 PowerShell。Release 是 GitHub 的一页发布记录，能挂多个文件。Tag 是 Git 中为某个提交保存的名字，例如 `gallery-002-acceptance-20261129`。Git 提交记录某刻的代码和索引。GitHub 的 **Releases** 页面列出已有发布记录。

**按钮和参数**　菜单 `5` 会先列出 Release。输入已有 Tag 看附件。若确需新建测试预发行版，输入 `+`、新 Tag，再输入屏幕上的 `PUBLIC <Tag>`。下面命令可查询同一记录。GitHub CLI 退出后需重新登录。

```powershell
$repo = 'menggou1/chunmomo-gallery-hd'
$tag = 'album-002-hd-v1'
gh release list --repo $repo
gh release view $tag --repo $repo --json tagName,isDraft,isPrerelease,assets,url
```

**成功与恢复**　已有 Tag 会返回发布网址和附件。草稿可能不可供站点公开访问。程序追加由数字序号和类型命名的附件，复核后重用同名相同内容，遇到同名但不符时停下。这里的哈希是文件字节的校验指纹。测试 Release 不应设为项目最新正式版本。单附件上限见 [GitHub 官方限制](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)。

**接口分工**　菜单 `7 → 1` 上传、核验并写索引，`7 → 2` 仅用已有远端附件和本地回执重建。菜单没有删除 Release、Tag 或附件的入口。

**下一步**　使用本地成果读 [06](#06-索引如何生成更新与校验)；需要远程处理读 [05](#05-云端处理功能及状态说明)。

## 05 云端处理功能及状态说明

**何时与位置**　希望让 GitHub Actions 代为处理单册且能提供可靠下载地址时。进入本仓库，在 PowerShell 计算待下载文件的 SHA-256。在浏览器打开本仓库的 **Actions → Process and publish one album → Run workflow**，或使用管理菜单 `11`。

```powershell
$archive = 'D:\Downloads\baidunetdisk\chunmomo\002.gz'
(Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash
gh run list --repo menggou1/chunmomo-gallery-hd --workflow ingest.yml --limit 5
```

**如何准备输入**　Secret 是 GitHub 保存并注入任务的保密值。为私有 HTTPS 下载在 **Settings → Secrets and variables → Actions** 配置 `GALLERY_SOURCE_URL`。加密原包还需要 `ARCHIVE_PASSWORD`。若已合法公开暂存一个包，可用同仓库公开 `release_tag` 和 `source_asset` 文件名，填写该暂存包自身的哈希。

已确认归档可公开、且需暂存到已发布的 Release 时，可在该 Release 页面点编辑并上传文件，或执行以下命令。只归档获准公开的文件。压缩包本身会公开。

```powershell
$tag = 'album-002-hd-v1'
$staged = Read-Host '输入已核验、已批准公开的归档完整路径'
if ((Read-Host '输入 PUBLIC ARCHIVE 确认这个归档可以公开') -ceq 'PUBLIC ARCHIVE') {
    gh release upload $tag "$staged" --repo menggou1/chunmomo-gallery-hd
    Get-FileHash -Algorithm SHA256 -LiteralPath $staged
}
```

在 Release 附件列表看到该文件后，用上面打印的哈希提交任务。上传中断时先检查已有文件名和摘要；同名文件如已存在请核对，保留原文件。

| 字段 | 填写方式 |
| --- | --- |
| `batch`, `title` | 批次 `002`；展示名自动解析，旧 title 字段不再覆盖 |
| `source_sha256` | 上述 64 位哈希，必须对应实际下载文件 |
| `source_label` | 本册用 `third_party_leakage` |
| `max_write_gib` | 每阶段写入上限，默认 4 |
| `publish_assets` | 默认关闭，只处理、核验并报告。维护者确认公开后可勾选，菜单输入 `PUBLIC 002` |
| `release_tag`, `source_asset` | 公开发布需要现有 Release Tag；读取公开暂存包时再加文件名 |

**成功与恢复**　`queued` 是等待运行，`in_progress` 是正在运行，`success` 是所选操作成功。仅处理时日志应有本地核验结果，云端临时工作目录随任务结束回收。公开发布时还会出现 `verified-catalog`。这是 Actions 的 **Artifact**，即限期保存的运行产物。它只有候选索引，保留 7 天。失败时点开第一个红色步骤，核对下载时效、哈希、密码和 Release 权限后重新运行同一批次。

**下一步**　发布模式读 [06](#06-索引如何生成更新与校验) 导入候选；仅处理模式读 [09](#09-查看当前进度) 看状态。

## 06 索引如何生成、更新与校验

**何时与位置**　已有本地回执或云端发布成功时。从本仓库打开 PowerShell。索引是网页读取的文件清单；索引契约是结构和字段规则，例如每个地址必须属于本仓库，每个图片版本必须带字节数、尺寸和哈希。程序会生成 JSON。

**按钮和参数**　菜单 `7` 有三条路径。上传本机附件选 `1`；上传已完成、需恢复索引时选 `2`；云端候选选 `3`。在 GitHub Actions 打开成功的运行，在 **Artifacts → verified-catalog** 下载并解压。只导入指定的批次 ID。直接 CLI 示例：

```powershell
$py = '.gallery/venv/Scripts/python.exe'
$tag = 'album-002-hd-v1'
# 每次只选择适合当前状态的一条
& $py -m gallery_hd --max-seconds 1800 publish --batch 002 --release $tag
& $py -m gallery_hd index-release --batch 002 --release $tag
$candidate = 'work/cloud-002/index.json'
& $py -m gallery_hd apply-index --candidate $candidate --album 002
& $py -m gallery_hd check-index --remote
git diff -- catalog/index.json
```

如果通过 GitHub CLI 下载候选，先在菜单 `10` 记下成功发布运行的 Run ID。命令会生成上面示例使用的 `work/cloud-002/index.json`。

```powershell
$runId = Read-Host '请输入成功发布的 Run ID'
gh run download $runId --name verified-catalog --dir work/cloud-002 --repo menggou1/chunmomo-gallery-hd
```

下载前请使用一个空的输出目录。找不到产物时核对 Run ID、是否勾选公开发布、运行结果及产物有效期。

**成功与恢复**　上传或重建得到 `"phase": "indexed"`。导入云端候选得到 `"applied": "002"`。校验单册应显示 `"valid": true, "albums": 1, "verifiedAssets": 33`。其他册数按实际输出判断。核验失败会保留原索引，遇到锁或中断见 [10](#10-中断失败与恢复)。候选合并不会用云端旧索引替换全部相册。

**下一步**　[07 本地网页预览](#07-本地网页预览)。

## 07 本地网页预览

**何时与位置**　导入后先检查展示，或确认发布索引可读取时。从本仓库打开 PowerShell，再打开浏览器。

```powershell
$py = '.gallery/venv/Scripts/python.exe'
$out = 'dist/preview-002-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $py -m gallery_hd build --batch 002 --output $out
& $py -m http.server 8000 --bind 127.0.0.1 --directory $out
```

**按钮和参数**　菜单 `9` 输入 `002` 可预览本地图片，直接回车则用公开索引。CLI 中省略 `--batch 002` 也会读取公开索引。浏览器打开 [本机预览](http://127.0.0.1:8000/)，点开相册，再点一张缩略图；在查看器顶部的版本框选择「原图」。

**成功与恢复**　002 列表有 11 张图，查看器能切换图片并加载原图。出现端口占用时改成 `8001`，浏览器地址也改为 `http://127.0.0.1:8001/`。输出路径已存在时用新目录。结束服务按 Ctrl+C。

**下一步**　准备上线读 [08](#08-github-pages-部署)，否则可保留在本机继续管理。

## 08 GitHub Pages 部署

**何时与位置**　只在已审阅公开索引且要让访客看到它时。从本仓库打开 PowerShell。到本仓库的 **Settings → Pages** 确认 Source 为 **GitHub Actions**。当前仓库已配置过。

```powershell
$py = '.gallery/venv/Scripts/python.exe'
& $py -m gallery_hd check-index --remote
git status --short
git diff -- catalog/index.json
# 索引确有改动且已审阅时才执行以下三条
git add -- catalog/index.json
git commit -m 'catalog: publish verified album 002'
git push origin main
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1
```

**按钮和参数**　管理菜单 `12` 会确认本地提交和远程 `main` 对齐，再核验索引。输入 `DEPLOY` 才提交部署任务。也可以在 **Actions → Deploy HD gallery to Pages → Run workflow** 选择 `main`。Git 提交记录本地索引版本，推送把提交复制到远程。Pages 部署把远程已提交版本复制到网站。

**成功与恢复**　构建与部署两个任务都显示绿色，打开部署报告链接应看见相册。Git 提示远程有新提交时，先保存本地工作并审阅远端差异，合并之后再推送；Pages 构建失败先查索引或附件，部署失败先查 Pages 设置和环境审批。可查看 [公开页面](https://menggou1.github.io/chunmomo-gallery-hd/)。

**下一步**　[09 查看当前进度](#09-查看当前进度)。

## 09 查看当前进度

**何时与位置**　处理完成、窗口关闭、远端排队或看不到更新时。从本仓库启动 PowerShell。菜单 `4` 看本地，`10` 看云端，输入 Run ID 看单次运行细节。直接命令如下。

```powershell
$repo = 'menggou1/chunmomo-gallery-hd'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Status
gh run list --repo $repo --limit 10
$runId = Read-Host '粘贴要观察的 Run ID'
gh run watch $runId --repo $repo --exit-status
```

**参数与正常输出**　Run ID 是 Actions 每次运行的数字编号。批次状态 `prepared: true` 表示本地图片齐全，`uploaded` 表示已上传，`verified` 表示已复核远端，`indexed` 表示索引已写入。本地 `indexed` 之后仍需提交和部署。

**成功与恢复**　观察到 `success` 才进入下一步。等待审批、排队、取消和失败有各自状态。没有本地状态且刚启动失败时，先查看原窗口或 Actions 的第一个错误步骤。

**下一步**　有失败读 [10](#10-中断失败与恢复)，需要释放空间读 [11](#11-安全清理与磁盘管理)。

## 10 中断、失败与恢复

**何时与位置**　报错、卡在批次锁或已有部分附件时。从本仓库打开 PowerShell，先使用菜单 `4` 与 `10` 查看状态，再按下表处理。

| 现象 | 恢复入口 | 成功标志 |
| --- | --- | --- |
| 密码、分卷、容量错误 | 菜单 3 检查同册文件后，用相同批次再导入 | 出现 `prepared: true` |
| 上传中断、接口限流 | 按返回时间等待，菜单 7 → 1 用同一批次、同一 Release 续传 | 已匹配附件被重用，索引更新 |
| 已有完整远端附件，索引缺失 | 菜单 7 → 2，或用 7 → 3 导入对应云端候选 | 通过菜单 8 远端校验 |
| 云端中断 | 在 Actions 重新运行同一配置，续用原 Release | 上传通过并产生新候选产物 |
| 同名附件但哈希不符 | 保留现场，核对本地回执和远端摘要，由维护者决定后续 | 远端核验通过 |

```powershell
$py = '.gallery/venv/Scripts/python.exe'
& $py -m gallery_hd status --batch 002
Get-Content -LiteralPath 'work/002/.lock' -ErrorAction SilentlyContinue
```

**按钮和参数**　锁文件写有机器名和进程号。仅在确认本机和其他机器均无该任务运行时，才可保留旧锁并改名归档。

```powershell
if ((Read-Host '确认原任务已退出。输入 ARCHIVE 002') -ceq 'ARCHIVE 002') {
    Rename-Item -LiteralPath 'work/002/.lock' -NewName ('.lock.interrupted-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
}
```

**成功与恢复**　旧锁仍在，原锁路径解除占用。进程仍在或不清楚锁的归属时等待或联系对应运行者。需要重新处理已有完整批次，指定新工作根目录，例如 `--work work/retry`。

**下一步**　[09 查看进度](#09-查看当前进度) 或 [11 查看存储](#11-安全清理与磁盘管理)。

## 11 安全清理与磁盘管理

**何时与位置**　磁盘不足或曾多次构建预览时。从本仓库打开 PowerShell。菜单 `1` 查看余量，以下命令列出本地批次和预览路径。

```powershell
Get-PSDrive -PSProvider FileSystem
Get-ChildItem -LiteralPath work,dist -Directory -ErrorAction SilentlyContinue |
    Select-Object Name, FullName, LastWriteTime
& '.gallery/venv/Scripts/python.exe' -m gallery_hd verify --batch 002
```

**按钮和范围**　云端运行临时目录随任务结束回收。应用尚未实现自动批量队列、暂存资源管理和自动清理。菜单可查单册和 Release 清单；应用没有删除资源的命令。先检查没有运行中的批次，再核验远端索引及独立介质保存的源。预览目录可从已核验回执重建；源包、历史版本和远端附件由维护者另行决定是否保留。

**确认与恢复**　任何人工清理前先核对确切路径和恢复来源的哈希。由维护者在资源管理器选中对应生成产物，复查名称与位置后确认移入回收站。如果无法独立恢复、校验不通过或系统提示永久删除，取消并保留现场。应用不把人工清理自动记作 `cleaned`。

核对外层包备份的示例。实际路径按备份介质修改，并单独确认密码与所需分卷可用。

```powershell
$source = 'D:\Downloads\baidunetdisk\chunmomo\002.gz'
$backup = 'E:\gallery-recovery\002.gz'
$sourceHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $source -ErrorAction Stop).Hash
$backupHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $backup -ErrorAction Stop).Hash
if ($sourceHash -cne $backupHash) { throw '备份校验失败，停止清理。' }
Write-Host '外层包备份哈希匹配。'
```

**下一步**　[12 常见问题](#12-常见问题)。

## 12 常见问题

**何时与位置**　不确定卡在哪一步时，从本仓库打开 PowerShell 并进入菜单。可先执行以下检查。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Check
& '.gallery/venv/Scripts/python.exe' -m gallery_hd check-index --remote
```

| 问题 | 解释和下一步 |
| --- | --- |
| 本地已经能看，网页为什么为空？ | 本地预览取 `work` 产物；公开网页需要发布附件、生成并推送索引，再部署。见 [06](#06-索引如何生成更新与校验) 与 [08](#08-github-pages-部署)。 |
| `.gz` 为什么可以读成 7z？ | 程序读文件头。本项目的 002 外包是改扩展名的 7z，并含内层分卷。见 [03](#03-单册-002-的完整导入演示)。 |
| 一张图为什么有三个文件？ | 列表用缩略图，查看器默认用预览，原图按需加载。 |
| 同一批次可以再发布吗？ | 同 Tag 可安全续传，已有相符附件会重用。见 [10](#10-中断失败与恢复)。 |
| 为什么云端运行成功却没有候选产物？ | 可能只选择了处理核验，查看运行输入的 `publish_assets`。见 [05](#05-云端处理功能及状态说明)。 |
| 需要我编辑 JSON 吗？ | 菜单 7 负责生成、重建和合并，菜单 8 复核。 |

**成功与恢复**　判断标准分别是本地回执齐全、远端附件通过校验、Pages 部署成功。命令提示失败时按相应章节处理，保留源文件和错误信息。

**下一步**　回到 [目录](#目录) 对应操作；需要自动化时用下列 CLI。

## 附录 完整 CLI 命令参考

**位置**　在仓库根目录打开 PowerShell。以下为已实现命令。全局参数须放在子命令前，默认工作目录 `work`；`--max-write-gib` 和 `--max-seconds` 的默认值为 4 GiB 和 900 秒。处理器会留出 512 MiB；默认最多解 3 层。失败会返回非零退出码。

```powershell
$py = '.gallery/venv/Scripts/python.exe'
$sample = 'D:\Downloads\baidunetdisk\chunmomo'
$tag = 'album-002-hd-v1'
& $py -m gallery_hd --help
& $py -m gallery_hd --work work/other --max-write-gib 4 prepare "$sample\002.gz" --batch 002 --source-label third_party_leakage --password-file "$sample\解压码.txt" --max-depth 3
& $py -m gallery_hd --work work/other status --batch 002
& $py -m gallery_hd --work work/other verify --batch 002
& $py -m gallery_hd --max-seconds 1800 publish --batch 002 --release $tag --index catalog/index.json
& $py -m gallery_hd index-release --batch 002 --release $tag --index catalog/index.json
& $py -m gallery_hd apply-index --candidate work/cloud-002/index.json --album 002 --index catalog/index.json
& $py -m gallery_hd check-index --index catalog/index.json --remote
& $py -m gallery_hd build --index catalog/index.json --output dist/public-review
& $py -m gallery_hd build --batch 002 --output dist/local-review
# 下载前由安全环境设置 GALLERY_SOURCE_URL，值不写入命令历史
$sha = (Get-FileHash -Algorithm SHA256 -LiteralPath "$sample\002.gz").Hash
& $py -m gallery_hd fetch --sha256 $sha --output work/cloud-source/002.gz
```

| 命令 | 关键参数及正常输出 | 失败恢复 |
| --- | --- | --- |
| `prepare` | 本地输入、批次、标题、来源；`prepared: true`。密码可用单行 UTF-8 或带 BOM 的 UTF-16 文件，或 `GALLERY_PASSWORD`。 | [03](#03-单册-002-的完整导入演示)、[10](#10-中断失败与恢复) |
| `filter-add` / `filter-scan` / `filter-check-index` | 多规则维护、只读扫描报告及索引残留检查；完整示例见专题。 | [13](#13-广告图片内容过滤) |
| `status` / `verify` | `--batch` 指向回执；阶段或本地核验计数。 | [09](#09-查看当前进度) |
| `publish` | 复用并上传 Release 附件，再写 `--index`；`indexed`。 | [04](#04-release-管理功能及接口说明)、[10](#10-中断失败与恢复) |
| `index-release` | 同样的参数，仅用现有远端附件生成索引；`indexed`。 | [06](#06-索引如何生成更新与校验) |
| `apply-index` | 读取候选文件，核验指定 `--album` 后合并；`applied`。 | [06](#06-索引如何生成更新与校验) |
| `check-index` | 可用 `--remote` 再核验附件；`valid: true`。 | [06](#06-索引如何生成更新与校验) |
| `build` | `--batch` 选本地回执，否则用 `--index`；新输出目录得到 `built: true`。 | [07](#07-本地网页预览) |
| `fetch` | 下载到未占用路径，校验给定摘要；`downloaded: true`。 | [05](#05-云端处理功能及状态说明) |

维护者验收环境：

```powershell
$py = '.gallery/venv/Scripts/python.exe'
$env:GALLERY_TEST_ROOT = 'D:\Downloads\baidunetdisk\chunmomo'
& $py -m unittest discover -v
& $py -m pip install playwright==1.61.0
& $py -m playwright install chromium
& $py -m tests.browser_smoke --site-root dist/local-review
& $py -m tests.browser_smoke --site-url 'https://menggou1.github.io/chunmomo-gallery-hd/' --index catalog/index.json
```

`GALLERY_TEST_ROOT` 指向含 `002.gz`、`002/`、`解压码.txt` 的只读测试目录。未设时 CI 跳过样本测试，仍执行与图片无关的校验。浏览器脚本预期输出 `Browser checks passed`，依赖下载失败可用 `--browser-executable` 指定已安装 Chromium。实际联调记录见 [开发计划](../PLAN.md)。

[返回目录](#目录)

## 13 广告图片内容过滤

[目录](#目录) · [索引管理](#06-索引如何生成更新与校验) · [失败恢复](#10-中断失败与恢复) · [像素验收](#14-前端逐像素验收)

**已实现**　所有 `prepare` 入口（包括管理菜单和云端）默认在复制原件、生成缩略图/预览和索引之前执行内容过滤。配置中已有维护者提供的真实 `297.jpg` 指纹，图片本身不提交、不公开。文件可以改名或不存在；不根据文件名、尺寸或大小排除。SHA-256 精确匹配优先；感知识别同时核验两个 256 位哈希和颜色指纹。高置信度自动排除，疑似匹配进入报告并阻止本批次生成，等待人工决定。无广告目录正常完成；全广告目录明确返回无可发布图片，不产生正式索引。源文件始终只读。

**添加多个排除样本**　在本仓库 PowerShell 中执行。先由维护者指定真实样本，使用唯一规则 ID；重复 ID 会报错。只保存指纹，不复制样本。配置文件应保留在版本管理中；不要把样本路径或图片加入 Git。

```powershell
$py = '.gallery/venv/Scripts/python.exe'
$ad = 'D:\Downloads\baidunetdisk\chunmomo\002\002\蠢沫沫 - NO.002 95式旗袍[11P-157.3M]\297.jpg'
# 查看现有规则；297 已内置，不要重复添加
Get-Content -LiteralPath '.\filters\exclusions.json' -Raw
# 仅在添加新的、已由维护者指定的真实样本时运行
$newSample = Read-Host '新排除样本的实际完整路径'
$newRule = Read-Host '唯一规则 ID，例如 other-ad'
& $py -m gallery_hd filter-add $newSample --id $newRule
```

成功输出 `{"added":"other-ad","sha256":"..."}`。多个样本逐条追加到 `rules` 数组。`--exclusions <JSON路径>` 仅给 `filter-add`、`filter-scan` 离线维护候选配置；实际 `prepare`、发布及复核统一按仓库当前 `filters/exclusions.json` 检查。候选配置经维护者确认后再合入默认文件，人工恢复也修改默认文件。配置损坏会报错并停止，不会跳过过滤；从 Git 恢复正确配置或修正 JSON 后重试。

**只读扫描和查看报告**　报告必须放在原始目录之外，已有报告不覆盖。以下路径中的 `run1` 每次换新名称。

```powershell
& $py -m gallery_hd filter-scan ([IO.Path]::GetDirectoryName($ad)) --report work/filter-run1/002.json
$r = Get-Content -LiteralPath 'work/filter-run1/002.json' -Raw -Encoding UTF8 | ConvertFrom-Json
$r | Select-Object scanned,excluded,review,kept,rulesSHA256
$r.records | Where-Object { $_.action -ne 'keep' } | Format-Table relativePath,action,method,confidence,sha256
```

002 预期 `scanned=12, excluded=1, review=0, kept=11`。实际处理还会把报告保存在 `work/<批次>/filter-report.json`，记录完整路径、相对路径、SHA-256、匹配方式、规则、分数及感知距离。该报告保存在本机，不复制到静态站点。`confidence` 是相似证据分数，不代表统计概率。`filter-scan` 输出 `review>0` 时仍成功完成扫描，但 `prepare` 遇到疑似条目会以退出码 1 阻断。

**疑似误判与恢复误排**　先用系统图片查看器核对报告中的实际文件。只对维护者确认的那个 SHA-256 决定：正常图片写 `include`，广告写 `exclude`；不会放宽整条感知规则。恢复不需要找回源图，因为程序未删除或修改它。下例交互输入报告中的完整摘要，不要直接照抄广告样本摘要作为正常图。

```powershell
$rulePath = (Resolve-Path '.\filters\exclusions.json').Path
$config = Get-Content -LiteralPath $rulePath -Raw -Encoding UTF8 | ConvertFrom-Json
$sha = Read-Host '输入已人工核对图片的完整 SHA-256'
if ($sha -notmatch '^[0-9a-f]{64}$') { throw 'SHA-256 格式错误' }
$decision = Read-Host '正常图输入 include，广告输入 exclude'
if ($decision -notin @('include','exclude')) { throw '决定无效' }
$config.decisions | Add-Member -NotePropertyName $sha -NotePropertyValue $decision -Force
[IO.File]::WriteAllText($rulePath, ($config | ConvertTo-Json -Depth 20) + "`n", [Text.UTF8Encoding]::new($false))
# 重新扫描，使用新的报告路径
& $py -m gallery_hd filter-scan ([IO.Path]::GetDirectoryName($ad)) --report work/filter-run2/002.json
# 使用新的工作根目录，批次仍为 002，避免覆盖旧回执
& $py -m gallery_hd --work work/filter-run2 prepare ([IO.Path]::GetDirectoryName($ad)) --batch 002 --source-label third_party_leakage
& $py -m gallery_hd --work work/filter-run2 verify --batch 002
```

预期 `prepared:true`，随后 `verified:local`。若只是恢复一张正常图片，图片数应增加 1，其他正常图片摘要应一致。若决定有误，删除对应 `decisions` 属性或改为相反决定，再在新工作目录重跑。准备失败的原工作目录可保留报告重试，但已有 `prepared` 的目录不覆盖。旧版含广告的回执会被当前规则阻止发布，应从原始资料重建，不能手改回执隐藏广告。

**检查索引**　先对涵盖实际来源的目录扫描，再检查本地或正式索引。

```powershell
& $py -m gallery_hd filter-check-index --report work/filter-run1/002.json --index catalog/index.json
& $py -m gallery_hd filter-check-index --report work/filter-run2/002/filter-report.json --index work/filter-run2/002/prepared/index.json
& $py -m gallery_hd check-index
```

通过输出 `filterIndexClean:true` 和 `checkedFingerprints`；含广告或待确认摘要时退出码 1，列出残留名称。此检查只覆盖该报告的原图摘要，不能推断未扫描来源或未知重编码版本；完整保证来自重新 `prepare` + `verify`。`check-index` 同时拒绝当前默认配置已知的精确广告摘要。恢复后的正式发布仍走 [04](#04-release-管理功能及接口说明) 和 [08](#08-github-pages-部署)，本专题不替维护者上传、删除历史附件或部署。

## 14 前端逐像素验收

[目录](#目录) · [过滤专题](#13-广告图片内容过滤) · [验收记录](acceptance/ui-parity-resource-filter.md) · [前端来源](../frontend/UPSTREAM.md)

**已实现**　源文件位于 `frontend/`；编译结果提交到 `site/`，日常 Python 构建无须安装 Node。修改前端时需要 Node.js/npm。测试依赖只用于开发；下面固定的浏览器版本与本次验收不同也允许复跑，但同一次比较两端必须使用同一浏览器。不可用合成图片、拦截请求或模拟索引替代验收。

```powershell
$py = '.gallery/venv/Scripts/python.exe'
$ad = 'D:\Downloads\baidunetdisk\chunmomo\002\002\蠢沫沫 - NO.002 95式旗袍[11P-157.3M]\297.jpg'
npm ci --ignore-scripts
npm run check:frontend
npm run build:frontend
& $py -m pip install -r requirements-test.txt
& $py -m playwright install chromium
# 旧仓库只读，固定提交 fae388c；输出路径每次换新名称
node tests/prepare_reference.mjs 'D:\document\projects\chunmomo-gallery' work/parity-run1/reference
# 真实广告及 002 全流程验收，自动构造的仅是同一真实图片的改名、缩放、重编码和亮度变体
& $py -m tests.resource_filter_acceptance --sample $ad --output work/parity-run1/resources
# 本次维护者额外授权 001；此处只做本地处理，不发布它
& $py -m gallery_hd --work work/parity-run1/resources/processed prepare 'D:\Downloads\baidunetdisk\chunmomo\001\001' --batch 001 --source-label third_party_leakage
& $py -m gallery_hd filter-scan 'D:\Downloads\baidunetdisk\chunmomo\001\001' --report work/parity-run1/scan-001.json
& $py -m tests.prepare_parity_target --work work/parity-run1/resources/processed --reference work/parity-run1/reference --output work/parity-run1/target
& $py -m tests.ui_parity --reference work/parity-run1/reference --target work/parity-run1/target --output work/parity-run1/pixels
# 实际 HTTP 404、真实文件恢复重试及原生触摸滑动
& $py -m tests.ui_interactions --reference work/parity-run1/reference --target work/parity-run1/target --output work/parity-run1/interactions
# 含真实外层/分卷样本的回归；密码只在本地读取，不输出
$env:GALLERY_TEST_ROOT = 'D:\Downloads\baidunetdisk\chunmomo'
& $py -m unittest discover -v
```

预期资源验收 `positiveMatches=4, falsePositives=0, negativeTotal=11, preparedPhotos=11, preparedAssets=33`；001 扫描 `scanned=48, excluded=1, kept=47, review=0`。交互补充验收预期 `pairs=3, totalDifferentPixels=0`。像素验收输出每组 `maxDifferentPixels=0` 和最终 `totalDifferentPixels=0`，否则非零退出。`result.json` 记录全部矩形、未遮罩差异、实际图片/控件边界面积、完整 UI 比较面积和浏览器版本。`*-raw.png` 为原始截图，`*-legacy.png`/`*-hd.png` 为仅隐藏图片绘制和必要版本控件后的完整 UI 对照（封面编号、张数、加载文字、边框仍参与比较），`*-diff.png` 为逐像素差异图。不能把总差异非零改成宽松阈值；先看差异图，修复源码，再在新输出目录重跑，保留失败证据。

参考站点使用旧仓库真实 001/002 索引的子集，保持原始元数据和 Release 地址；目标使用真实原件产生的 HD 回执，相册显示名称与参考一致。视图图片名保留旧版序号，匹配数量时沿用旧索引的帧几何；原始文件名、尺寸及实际变体 URL 保留在 HD 索引中。相册内容只在本机处理，正式索引仍只有 002。加载状态通过延后真实文件 HTTP 读取产生，不使用伪造响应。旧版图片需要联网读取真实 Release 附件；网络失败应保留阻断和失败截图，恢复网络后重跑，不能用占位图片代替。

若没有 Playwright 浏览器，按上面的 install 命令安装；也可为 `tests.ui_parity` 或 `tests.browser_smoke` 指定 `--browser-executable 'C:\完整路径\chrome.exe'`。输出已存在时换新目录，不删除旧证据。缺少真实 001/002、297.jpg、外层或分卷时，先报告缺项，不生成替代资源。`prepare_reference` 若旧仓库版本改变会停止；应先明确审查新旧版本，不自动改基准。

## 15 Release 命名规范与迁移

[目录](#目录) · [Release 管理](#04-release-管理功能及接口说明) · [广告过滤](#13-广告图片内容过滤) · [站点部署](#08-github-pages-部署)

**已实现的规范**

| 项目 | 示例 | 含义 |
| --- | --- | --- |
| 原图 | `001-original.jpg` | 第 1 张图片的原始字节；扩展名按实际格式 |
| 预览 | `001-preview.webp` | 同一张图片的预览 |
| 缩略图 | `001-thumbnail.webp` | 同一张图片的缩略图 |
| Tag | `album-002-hd-v1` | 002 相册，高清资源第 1 次修订 |
| 相册名 | `蠢沫沫 - NO.002 95式旗袍[11P-157.3M]` | 直接取图包内图片最深公共文件夹名称 |

广告在编号前排除，保留图片按原有自然顺序编号，与旧版同源序号对应。本轮对 002 会逐张读取旧 Release 的真实图片核对对应关系。三版本共用序号，摘要独立保留在索引中；文件名不能代替 SHA-256。内容变更使用 v2、v3，不覆盖同名不同内容文件、不重用旧 Tag。旧摘要命名的索引/回执仍可核验和预览，但不能直接用于新发布，应从真实源图在新 work 重跑；后续新发布统一规范 Tag。图包根目录直接散放图片而没有具名文件夹时，解包导入明确报错，应改用实际图片目录，不能把临时 layer 目录显示成相册名称。

**重新处理，避免覆盖旧回执**　在仓库 PowerShell 使用新工作根目录，batch 仍为真实相册 ID。原图源目录、旧回执及历史附件全部保留。名称自动解析，旧 `--title` 参数仅兼容旧脚本、不会覆盖实际文件夹名。

```powershell
$py = '.gallery/venv/Scripts/python.exe'
$gh = 'C:\Program Files\GitHub CLI\gh.exe'
$repo = 'menggou1/chunmomo-gallery-hd'
$tag = 'album-002-hd-v1'
$work = 'work/naming-v1'
$source = 'D:\Downloads\baidunetdisk\chunmomo\002\002'
& $py -m gallery_hd --work $work prepare $source --batch 002 --source-label third_party_leakage
& $py -m gallery_hd --work $work verify --batch 002
$index = Get-Content -LiteralPath "$work/002/prepared/index.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$index.albums[0].title
$index.albums[0].photos | Select-Object position,name
Get-ChildItem -LiteralPath "$work/002/prepared/assets" | Select-Object Name
```

预期 `photos=11, assets=33`，标题为上述最内层文件夹名，附件从 `001-original.jpg` 到 `011-thumbnail.webp`。文件已存在时换新 work 路径；解密失败按 [10](#10-中断失败与恢复) 处理。管理工具可用 `-Work $work` 指定同一工作根目录。

**创建或核对 Release**　先查看已有标签。`--target` 必须使用已推送并验证的代码提交；下列命令只在新的 Tag 尚不存在、且维护者确定发布时执行。本轮使用新的规范 Release 保留旧联调 Release，避免旧链接在站点切换前失效。

```powershell
& $gh release view $tag --repo $repo --json tagName,assets,url
# 仅在确认不存在该 Tag 时创建；先填入已推送的代码 SHA
$codeSha = Read-Host '已推送并验收的代码提交 SHA'
& $gh release create $tag --repo $repo --target $codeSha --latest=false --title $index.albums[0].title --notes '002 高清相册，规范数字序号和类型；过滤广告，原图/预览/缩略图各 11 张。'
& $py -m gallery_hd --work $work --max-seconds 1800 publish --batch 002 --release $tag --index catalog/index.json
& $py -m gallery_hd check-index --remote
# 实际下载指定相册的全部附件校验；报告路径每次换新，既有证据不覆盖
& $py -m tests.release_naming_acceptance --album 002 --index catalog/index.json --report work/naming-v1/download-check.json
& $gh release view $tag --repo $repo --json tagName,assets,url
```

预期 `phase:indexed`，随后 `verifiedAssets:33`；真实下载验收同样返回 `verifiedAssets:33, actualDownloads:true`。下载失败会保存已完成记录和失败的公开 URL（不记录重定向签名），停止并保留报告；按网络或限流状态恢复后换新报告路径重跑，不放宽摘要/字节断言。核对 Release 只有正常图片的 33 个附件，每个序号恰有 original/preview/thumbnail 三类。上传中断时保留同一 work 和 Tag 重跑；相同附件校验后复用。若同名文件摘要不同，停止、保留记录并使用下一个修订号重新处理，不加 `--clobber`，不删除历史附件。

**提交、推送与上线**　按 [08](#08-github-pages-部署) 推送已核验的代码和正式索引，等待实际 CI 通过，再部署同一 main 提交。浏览器实测相册名、11 张图、缩略图/预览/原图实际请求，新地址均应含 `album-002-hd-v1` 和对应数字/类型文件名。云端输入的 title 已变为可选兼容字段；发布 Tag 使用新规范，公开暂存包用可选的 `source_release_tag` 指定实际所在旧 Tag，与目标 `release_tag` 分离；未填源 Tag 时沿用目标 Tag，保留旧调用兼容。仅处理模式不改已有附件。

**恢复**　切换前记录旧 catalog 的完整提交 SHA 和旧 Release URL。需要恢复站点时，从该提交读取原索引到独立文件，再由维护者审阅；旧索引若包含已排除广告，不得直接重新上线，应只恢复正常 11 张图片的旧地址。当前默认过滤和索引核验仍适用。旧联调 Tag `gallery-002-acceptance-20261129`、其附件及本地源图均不清理。正式迁移以站点、索引和 Release 附件的真实核验结果为准，不能以仅推送或构建成功代替上线验收。

历史扁平暂存包的拒绝示例（已实测失败并保留记录；不是成功发布示例）：

```powershell
$gh = 'C:\Program Files\GitHub CLI\gh.exe'
& $gh workflow run ingest.yml --repo menggou1/chunmomo-gallery-hd --ref main -f batch=002 -f source_label=third_party_leakage -f source_sha256=ecfe0cb0acab5333fce806dbc7340c12b502e89c2a013b62a9fbffaef795b0a2 -f source_release_tag=gallery-002-acceptance-20261129 -f source_asset=002-cloud-source.7z -f release_tag=album-002-hd-v1 -f publish_assets=true -f max_write_gib=4
& $gh run list --repo menggou1/chunmomo-gallery-hd --workflow ingest.yml --limit 5
```

这一个既有 `002-cloud-source.7z` 是扁平归档：实际下载与 SHA-256 校验成功，但 prepare 报“图包内缺少具名图片文件夹”，发布步骤跳过，不产生候选。不得手填或猜测名称来让它通过。成功云端发布需要保留真实最内层文件夹的源包；可由维护者提供该原包的私有 HTTPS 来源并配置现有 GALLERY_SOURCE_URL Secret，留空 source_asset/source_release_tag，目标仍选规范 release_tag。当前 002 已从本机保留目录的原图包完成迁移，不依赖这个旧扁平包。对有效输入，首次发布追加缺失附件，同名同摘要才能恢复。若只想处理，将 `publish_assets` 改为 `false`；不会上传候选。环境审批、密码或下载失败时查看实际运行日志并保留失败记录，不能换源包冒充验收。源 Tag、目标 Tag 和文件名均不包含 Secrets，密码仍只由已有 Secret 注入。

部署后实际站点烟测（使用已安装 Playwright 浏览器；可按第 14 节指定 --browser-executable）：

```powershell
& $py -m tests.browser_smoke --site-url https://menggou1.github.io/chunmomo-gallery-hd/ --index catalog/index.json
```

预期 `Browser checks passed`。请求必须为当前规范 Tag 的真实 URL，显示自动解析的相册名和 11 张正常图；缓存或网络问题应保存实际失败，待恢复后重试，不模拟响应。
