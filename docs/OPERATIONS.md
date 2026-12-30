# 人工操作手册

## 在 GitHub Actions 管理云端队列

日常操作直接打开 [Manage gallery queue](https://github.com/menggou1/chunmomo-gallery-hd/actions/workflows/queue-control.yml)，点 Run workflow，选择 main。先用默认 list 查看 Summary 的未完成任务和部署。再选操作，填 target，保留 apply 未勾选预览。核对后重新运行并勾选 apply 提交。每次都重新读取 gallery-queue，预览不锁定任务。

| mode | target | 提交效果 |
| --- | --- | --- |
| list | 留空 | 只读，不能勾选 apply |
| pause | 唯一编号（保留前导零）或完整任务 ID | 仅 queued → paused，已领取任务不能中断 |
| resume | 同上 | 仅 paused → queued，保留 retryAfter |
| retry | 同上 | 仅核验并重新排队指定的 failed 任务 |
| retry | all | 核验所有失败任务，同时将到期的失败部署改为 pending |

恢复或重试产生变更时会调度整个 Drain，其他符合条件的任务也可能公开发布。重试按源包草稿回执核对附件归属、大小和摘要，不处理发布端异常附件。非零字节 starter 仍需单独核查。未上传、本地中断、超大原包和原始分卷仍走各自流程。队列只认 gallery-queue，索引只认 main。开发前执行 `git pull --ff-only`，仅提交代码与文档，不将本地 JSON 覆盖到云端。

Windows PowerShell 可选操作（已登录 gh，在仓库根目录运行）：

```powershell
gh workflow run queue-control.yml --ref main -f mode=list
$target = Read-Host '输入列表中的编号或完整任务 ID，批量重试含部署填 all'
$mode = Read-Host '输入 pause、resume 或 retry'
gh workflow run queue-control.yml --ref main -f "mode=$mode" -f "target=$target"
gh run list --workflow queue-control.yml --limit 5
# 查看对应运行的 Summary，确认变更和发布范围后单独执行
gh workflow run queue-control.yml --ref main -f "mode=$mode" -f "target=$target" -F apply=true
```

底层 CLI 使用相同参数语义，已安装依赖时可直接调用。以下默认预览，确认后才给变更命令追加 `--apply`，无需本地队列数据库。

```powershell
$py = '.gallery/venv/Scripts/python.exe'
& $py -m gallery_hd queue cloud-control --mode list
& $py -m gallery_hd queue cloud-control --mode $mode --job $target
```

gh 返回运行链接或调度成功提示，实际结果看 Summary。preview=true 未写入。暂停与恢复返回 previous/status，重试返回 retried、deployments 和 outcomes。cooldown 等待 retryAfter（Unix 秒），leased 等租约结束，changed 重新查看列表，deferred 核查原草稿和附件后再试。回执异常可能只提交其他合格项。编号冲突改填完整 ID。状态冲突、超时、403/429 或调度失败先查 list 和运行记录，遵守等待期。已入队但 dispatched=false 时等待定时 Drain 或手动运行 Drain，无需重新上传。误暂停用 resume，已恢复且尚未领取可再 pause。已领取或已发布不能用该入口撤销。

## 源包传输与草稿诊断

菜单 01/02 仅处理本次选中的任务，05 专用于恢复失败或中断任务。上传入口先读取云端队列并核验已有回执，若云端查询异常则停止领取。已有完整草稿时补登记，不重复传输。同一源包未登记时通过云端 CAS 租约互斥，普通失败释放租约，硬中断后同一本地队列凭持久所有者恢复，其他进程等待租约到期或登记完成。菜单默认给本地传输 21600 秒，云端 Actions 仍为 3300 秒处理预算及 60 分钟硬超时。可在本地 CLI 单独调整传输预算（1 至 86400 秒）。

```powershell
$py = '.gallery/venv/Scripts/python.exe'
# 先由 01/02 或 queue add 登记真实资源；选择需要发送的任务。
$job = Read-Host '本次选定的完整任务 ID'
& $py -m gallery_hd queue upload --transfer-seconds 21600 --job $job
# 显式恢复失败任务。结果包括 outcomes 和远端重排任务。
& $py -m gallery_hd queue retry --summary --transfer-seconds 21600
# 只读草稿诊断。省略 --album 查询全部。
& $py -m gallery_hd queue draft-diagnose --album 005
```

仅完整源包的状态、字节数与 SHA-256 均一致时复用。outcomes 中 reused 是复用附件并登记，registered 是同步已有远端登记，transferred 表示实际传输，cooldown 表示等待期未到，deferred 表示核验阻断，failed 表示当前尝试失败。预算到期后未领取任务保持原状态；保留原文件、历史草稿并在恢复网络后重新执行选定任务或 05。

网页草稿导入已实现。先由维护者确认资源身份与分发授权，在 GitHub Release 网页创建非公开草稿，Tag 为 source-<三位以上相册编号>-<源包SHA256>，附件名为 source.7z，记录实际原包字节数。

```powershell
$tag = Read-Host '规范草稿 Tag'
$size = Read-Host '原始源包字节数'
& $py -m gallery_hd --max-seconds 3300 queue draft-import --tag $tag --size $size
# 或在 GitHub Actions 手动执行：
gh workflow run import-draft.yml --ref main -f "tag=$tag" -f "size=$size"
```

导入验证私有草稿、附件状态、归属、大小及摘要，首次登记实际下载核验原包；已登记直接核验现有回执并返回状态。成功后普通调度可能处理并公开图片，源包保留为草稿。失败时查看错误或 Actions 日志，保持远端附件，纠正实际输入后重试。诊断输出 releaseId、assetId、state、digestMatchesTag、referencedBy 和 releaseReferencedBy，历史草稿的删除仍需维护者独立确认并核验恢复来源。

### 扫描全部源包草稿并批量入队

打开 [Import verified source draft](https://github.com/menggou1/chunmomo-gallery-hd/actions/workflows/import-draft.yml)，选择 Run workflow，分支选 main。

- `single` 保持原有单项操作，需要 tag 和 size。
- `scan` 只读预览，tag 和 size 都留空。在运行摘要查看可登记编号和跳过原因。
- `all` 重新扫描执行时的全部源包草稿，tag 和 size 都留空。确认范围内所有资源均可公开处理后再执行。扫描与执行之间新增的草稿也会参与。只需限定某一项时用 single。

```powershell
# 只读扫描
gh workflow run import-draft.yml --ref main -f mode=scan
gh run list --workflow import-draft.yml --limit 3
# 确认全量导入后单独执行
gh workflow run import-draft.yml --ref main -f mode=all
```

等价的本地命令如下，使用当前 GitHub 登录账号。云端和本地二选一，不要并发执行。

```powershell
& $py -m gallery_hd --max-seconds 600 queue draft-scan
# 以下会实际下载核验并写入云端队列
& $py -m gallery_hd --max-write-gib 32 --max-seconds 3300 queue draft-import-all
```

输出 scanned、counts、drafts。eligible 仅表示远端元数据符合条件。批量导入按编号依次下载私有 source.7z，核对附件归属、大小、摘要和 7z 文件头，登记成功为 queued，后续由 Drain 调度处理。无需手填大小，不新建 Release，不删除草稿。已登记（registered，含暂停和失败）及已上线（published）不重复登记。同编号同摘要优先最高 retry 版本，其余标记 duplicate。不同有效摘要冲突（conflict）、同编号已占用（busy）、starter、标签或附件异常均保留原件，核查后再处理。

每次登记单独保存。网络或限流中断时查看最后成功编号，等待连接恢复或限流到期后重跑 all。达到时限或写入预算不足（deferred）也可重跑。rejected 表示回执、格式或并发检查未通过，先核对草稿再重试。工作流成功仍需查看摘要中的跳过项。队列登记不代表已上线。

只读回归可用以下命令，逐一复核候选真实附件，预期显示扫描统计及 OK。若扫描期间草稿发生变化或连接中断，保留现场并稍后复查。

```powershell
$env:GALLERY_DRAFT_SCAN_LIVE = '1'
try { & $py -m unittest tests.test_draft_import -v } finally { Remove-Item Env:GALLERY_DRAFT_SCAN_LIVE }
```

只读真实队列回归可运行 `& $py -m tests.issue1_acceptance --database .gallery/queue.sqlite3 --work work/issue1-retry-check`。预期 passed=True，输出报告包含 005 历史附件和 007/008 暂停状态；失败记录在同一工作目录，检查实际远端元数据后使用新工作目录重跑。仅复制实际本地队列用于状态故障注入，不写远端队列或上传。

图片过滤与生成共用静态主帧策略。MPO 使用首帧计算指纹并制作预览和缩略图，原件字节完整保留。其他多帧动画报错。默认 105000000 像素，可在本地使用 `$env:GALLERY_MAX_IMAGE_PIXELS = '90000000'` 降低阈值，允许的最大配置为 110000000。内存按每像素 16 字节估计，默认 2048 MiB，可通过 `$env:GALLERY_IMAGE_MEMORY_MIB = '1536'` 配置 256 至 2048 MiB 的估计预算；两个限制取较小值。超限或无法解码时输出相对路径及可读取的实际格式、尺寸和帧数。真实 007/008 验收见 [专项记录](acceptance/issue1.md)。


## 队列概览、诊断与规模

菜单 **03** 显示总数、各状态数量及按本地登记顺序最近 10 项。输入 `S` 和状态代码（例如 `done` 或 `failed`）筛选，`A` 输入相册编号，`P` 查看全部；结果按登记顺序倒序，每页 20 条，`N`/`B` 翻页或输入页码，回车返回。无匹配时显示 0 条。菜单 **07** 显示当前 main、最新 CI、最新 Pages 和未完成部署；菜单 **04** 可通过相册编号或 #列表序号暂停或恢复，列表显示完整任务 ID。菜单 **10** 的 1/2/3 分别输出完整本地、云端或草稿诊断 JSON，含历史和回执，请妥善保管输出。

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
2. 打开本仓库的 `manage.ps1`，选 **01 上传源压缩包**，在现有文件选择器中选择文件；多册选 **02 批量上传**。程序展示文件名、完整路径和文件名编号参考，随后要求手动输入实际相册编号。输入 `35` 会规范为 `035`；参考编号不同时，必须先核实真实资源身份并明确确认。
3. 编号确认后直接入队。来源登记缺失或冲突时记录为 `unknown`。
4. 程序检查大小及磁盘、计算 SHA-256、上传非公开草稿、核验并登记队列。
5. 从 **03 队列概览与查询** 确认源包已远端核验且状态为 `queued` 或后续状态。上传进度显示字节数和 bytesPerSecond。`failed`、`blocked`、`oversize`、`multipart` 均不能视为上传成功。队列登记成功但触发失败时，任务仍保留，自动调度或 **05** 可恢复。
6. 从 **08 磁盘空间及安全清理** 选列表序号，程序实际下载保留的远端原包并核验其可恢复性，再明确确认仅删除那个下载副本。保留的远端原包是独立恢复来源，无须另复制本地备份；核验失败就保留下载文件。不要删除原始资料目录或历史附件。继续下载下一册。

```powershell
Set-Location 'D:\document\projects\chunmomo-gallery-hd'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1
```

资源授权和分发许可由上传者或维护者负责。菜单 01、02 的普通云端任务会自动公开原图、预览图和缩略图，源压缩包仍在非公开草稿中。编号和来源标识仅用于识别资源，程序不读取或同步历史许可记录。升级前检查尚未完成的云端任务，调度和重试也会走普通发布流程。仅做私有验收时不要通过普通队列上传。

| 菜单 | 用途与恢复 |
| --- | --- |
| 01 上传源压缩包 | 逐文件确认实际编号；失败保留输入及原包 |
| 02 批量上传 | 多选，每个文件独立确认编号；取消当前文件后继续下一项，同编号同摘要复用任务 |
| 03 队列概览与查询 | 本地持久化状态；重开工具不丢任务 |
| 04 云端队列管理 | 同步云端状态，选P/R及列表序号暂停/恢复未领取任务 |
| 05 重试失败任务 | 仅重试等待期已到的任务；不绕过限流 |
| 06 超大压缩包处理 | 1 本地预处理，2 发布已核验任务或续传。预处理列出超大包和原始分卷，按序号单选或多选（逗号或空格分隔），输入 1 确认后再提供密码文件。回车取消，无候选直接返回 |
| 07 索引与部署状态 | 显示索引提交及部署派发状态；dispatched 不等于部署成功 |
| 08 磁盘空间及安全清理 | 自动核验远端独立恢复来源，再逐文件确认 |
| 09 操作手册 | 打开本文件 |
| 10 高级诊断 JSON | 查看本地、云端或草稿诊断信息 |
| 00 退出 | 退出工具，队列保留 |

## 一次性设置

需要 Python 3.11、GitHub CLI 已登录，首次启动会创建项目虚拟环境。云端代码须进入 main，`gallery-publish` 环境需要 `ARCHIVE_PASSWORD` Secret，密码只在本地文件或 Secret 中保存。环境审批如已配置仍由维护者完成，不绕过。队列分支和草稿由程序创建；仓库需允许 Actions 写 contents/actions，受保护 main 不允许写入时保留候选并报告失败，不绕过保护。


## 附录 A：当前已实现命令、预期结果及恢复

以下均从本仓库 Windows PowerShell 执行；`$py` 和 `$job` 仅在当前会话使用，不含密码。`--work`、预算、数据库路径是高级参数，菜单日常操作自动选择。

```powershell
$py = '.gallery/venv/Scripts/python.exe'
$source = Read-Host '请输入准备公开图片的源包路径'
$passwordFile = 'D:\Downloads\baidunetdisk\chunmomo\解压码.txt'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Install
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Check
& $py -m gallery_hd --max-seconds 3600 queue add $source
& $py -m gallery_hd queue upload --transfer-seconds 21600
& $py -m gallery_hd queue status
& $py -m gallery_hd queue cloud-status
& $py -m gallery_hd queue retry
& $py -m gallery_hd queue disk
```

`Install` 预期 pip check 无冲突，`Check` 显示容量；依赖安装失败恢复网络后重复 Install，不删除已有环境。`add` 返回实际摘要和 duplicate；upload 显示进度，远端回执后 queued。若此后工作流触发失败，metadata.dispatch持久化原因，不能把它误报为源包上传失败或重新上传原包。上传中断重跑会复用已核验附件；单附件不支持字节续传。先核对云端登记，再搜索原始草稿及所有 retry-N；有效回执优先，否则按重试序号选择第一个完整副本。仅无有效副本时才上传，未完成附件保留。API 403/429 时按 Retry-After 或 reset 等待，05/ retry 不提前解除等待期。01/02 只处理本次选定任务，05 恢复已失败、上传中断或已暂存未登记的任务；云端 paused/done 状态保留。同名摘要冲突均停止并保留原件。

状态：`registered`→`uploading`→`staged`（远端核验）→`queued`→`processing`→`completed_private`，或普通任务进入 `pending_index`→`done`。已完成的私有任务不会自动转公开。失败为 failed（记录原因、尝试次数及 retryAfter），拒绝登记的原因也保存在本地。运行中云端任务有两小时租约；Actions 硬超时一小时，到期后调度恢复。paused 不领取。prepared 是本地生成完成，不表示已公开。SQLite 为 `.gallery/queue.sqlite3`，处理物位于 `work/<编号-摘要>/<编号>`；备份工作区时连同队列文件保存，运行中不要移动/删除。云端元数据及候选在 gallery-queue 分支，有 Git 历史；不复制本地路径、签名链接或 Secrets。

```powershell
# 仅选取候选列表中的完整任务 ID。不要使用相册编号代替 ID。
$local = (& $py -m gallery_hd queue disk | ConvertFrom-Json).localCandidates
$local | Format-List album,size,source,status,id
# 列表为空时停止。单选也可使用 --job $localId。
$localIds = (Read-Host '输入已确认的完整任务 ID，多个用空格分隔').Trim() -split '\s+'
if (!$localIds[0]) { return }
& $py -m gallery_hd --max-write-gib 16 --max-seconds 3600 queue local --password-file $passwordFile --local-jobs $localIds
$tasks = (& $py -m gallery_hd queue status | ConvertFrom-Json).tasks
$job = ($tasks | Where-Object album -eq '001' | Select-Object -First 1).id
# 未领取、未完成的云端任务才可暂停/恢复；恢复不提前解除限流。
& $py -m gallery_hd queue pause --job $job
& $py -m gallery_hd queue resume --job $job
# 本地预览，工作根由真实任务ID决定；输出须是未占用目录。
& $py -m gallery_hd --work "work/$job" build --batch 001 --output dist/review-001
& $py -m http.server 8000 --bind 127.0.0.1 --directory dist/review-001
```

成功后每项显示 `verified:local` 和附件数。磁盘不足、密码错误或中断时保留原件，处理原因后从列表重新选择。仅允许达到 2 GiB 的原包或原始分卷，状态为对应的初始状态、失败或中断的本地预处理。已核验的 `prepared` 不再列出。原始分卷摘要覆盖全部卷的连续字节，处理后仍保持独立队列，不将首卷误当完整源包上传。不能将不同源强行复用旧工作目录。暂停/恢复输出任务状态，已领取或不存在时退出1并保持原状态。预览输出目录冲突换新名称；浏览器打开 http://127.0.0.1:8000/ ，Ctrl+C结束服务。没有合规外部存储时，超限文件仅能在本机处理，云端验收待配置，不自动切割源包。

### 管理终端进度与中断恢复

本地处理依次显示任务筛选、密码文件检查、进程锁、源包校验、各层解压、图片过滤、派生物生成及附件复核。已知总量时显示数量和百分比。HTTPS 下载另外显示平均速度和预计剩余时间。长阶段约每 5 秒输出状态，进度走 stderr，stdout 只输出最终 JSON。密码文件须可读取并包含单行 UTF-8 或带 BOM 的 UTF-16 文本。空列表且未指定任务时返回 `{"results":[]}`。有候选但未选、含普通包或选择失效时整组拒绝，重新运行 `queue disk` 后选择。只使用 `localCandidates`，旧的 `oversize` 字段含历史记录。

菜单 03 中 `local_processing` 表示本地预处理，`prepared` 表示本地核验通过。云端的 `queued`、`processing`、`pending_index`、`done` 分别代表已排队、处理中、等待提交索引、索引已提交。旧版无云端回执的 `processing` 单列为可能中断的本地预处理。

普通包若停在旧版 `processing` 或 `prepared`，用菜单 01 或 02 重新选择同一原包和编号，或使用下方定向上传。无参数的 `queue upload` 也会包含这些可恢复项。云端已有同 ID 时核验并同步其状态，查询失败时停止，保留原记录。确认远端无登记且本地没有云端回执时，复核源包大小与 SHA-256 后恢复到待上传，沿用暂存核验和登记流程。保留本地成果，不把本地附件当作云端回执。摘要异常时核对原件，网络异常时等待冷却后重试。

```powershell
$uploadId = (Read-Host '从 queue status 核实并复制普通包完整任务 ID').Trim()
if ($uploadId) { & $py -m gallery_hd queue upload --job $uploadId --transfer-seconds 21600 }
```

进程锁最多等 20 秒，并受总运行时间限制。遇到占用时显示等待时间，能读到时显示最近登记的 PID 供核对。实际占用以操作系统的锁为准。进程退出后系统释放锁，留下的 `.worker` 或 `.lock` 文件可以继续使用。遇到占用提示时等待当前操作结束，或到持有锁的终端按 Ctrl+C，再重跑原命令。队列概览的云端同步遇到本地活跃写入时会跳过本地合并。

命令达到 `--max-seconds` 或上传使用的 `--transfer-seconds` 时开始停止。监控进程触发的超时返回退出码 124，阶段自行检测到预算耗尽时按原有错误退出码 1 返回。手动 Ctrl+C 返回 130，PowerShell 也可能直接结束当前脚本。监控进程给正常清理最多 2 秒，再终止尚未退出的进程。重新打开菜单 03 或用 `queue status` 检查任务，修正磁盘、输入或网络问题后重跑。本地中断时任务可能保留为 `failed` 或 `local_processing`，已生成的完整 `prepared` 回执会复核后复用，强制终止留下的 `.prepare-*` 暂存目录可留作排查。云端操作中断后先核对已有附件和租约，再按原有恢复流程重试。

远端暂存下载先写入同目录的 `.partial` 文件，大小与 SHA-256 均匹配后才创建正式目标。下载中断可重跑原命令。旧版本若已在正式目标留下不完整文件，程序会保留它并停止，请先核对该文件和独立恢复来源。重试时仍需满足剩余磁盘空间及写入预算。

```powershell
# 把 JSON 与实时进度分别交给脚本和终端。
$json = & $py -m gallery_hd --max-seconds 3600 queue local --password-file $passwordFile --local-jobs $localIds
if ($LASTEXITCODE -eq 0) { $json | ConvertFrom-Json }
```

复跑菜单测试使用仓库内 106 验收外包、原始分卷和 Issue 1 历史验收回执。022 用例将测试进程的大小阈值调整到原包实际大小，可指定已授权的真实 022 原包和对应密码文件。原包应在仓库所在盘，ExifTool 须在当前 PowerShell 的 PATH 中。

```powershell
$env:GALLERY_PROGRESS_022 = Read-Host '已授权的 022 原包完整路径'
$env:GALLERY_PROGRESS_PASSWORD_FILE = $passwordFile
& $py -m unittest tests.test_local_selection tests.test_observability -v
```

预期覆盖空队列、密码校验、锁与中断恢复、网络超时、运行预算及 PowerShell 输出。指定真实样本时会隔离运行中断复跑并核验 102 个附件。缺少样本时该用例显示跳过。测试失败先检查输出中的阶段、ExifTool 路径和剩余空间，再重试相同测试。测试使用临时队列。

本地准备、云端入库和队列共用 7z 解包流程，默认最多解包三层。同一目录并存图片和内包时，继续用同一密码解包，分卷由首卷入口读取。各层图片统一执行广告过滤和元数据净化，混合层保留内包所在的相册目录作为其内容的归属。内包损坏、缺卷、超深或解包失败时，整册停止。已保留的源包可在补齐分卷、核对密码或纠正输入后重跑，失败原因见批次状态或云端队列。单独本地 `prepare` 可用 `--max-depth` 调整深度，操作队列前先确认所需深度在默认范围内。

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

check 预期 remoteVerified=true, deleted=false，默认恢复证据还须 actualDownloadVerified=true；cleanup 再次核验后才 deleted=true，仅删除登记的下载文件。程序临时下载的核验副本自动回收，远端原包保留。源文件变化、恢复文件相同/硬链接、摘要不一致、远端缺失均拒绝清理。restore预期 restored=001, overwritten=false，网络失败保留失败文件，不能覆盖不同摘要；确认失败文件是程序新产生的下载临时副本后由维护者处理，原包保持在远端。也可从指定独立文件复制回原下载路径（先确认目标不存在）；重新 add 会按真实摘要识别原任务。程序不删除原回执、草稿、Release、Tag或历史版本。实际删除验收状态见 [开发计划](../PLAN.md)。

```powershell
# 高级云端诊断；常规操作无需执行。private-only绝不发布或合并。
& $py -m gallery_hd --max-write-gib 16 --max-seconds 3300 queue cloud --private-only
# 以下只供获准公开的自动工作流恢复；仍执行远端及并发门禁。
& $py -m gallery_hd --max-seconds 3300 queue finalize
& $py -m gallery_hd --max-seconds 600 queue deploy-check
& $py -m gallery_hd build --review --output dist/historical-review
```

cloud 预期 completed_private 或普通模式 pending_index；finalize 在索引格式及附件核验成功后提交 main 并集中派发 CI/Pages，受保护分支或并发冲突会停止、保留候选，不强推。deploy-check 只能在 Pages 内取得 GITHUB_SHA，等待同一 main SHA 的真实 CI；本地调用退出1是预期。review 仅生成本地历史索引审查站点，不能作为部署许可。dispatched 仅表示调用成功，需看实际 CI/Pages 结果；失败保留队列 outbox 和运行日志，维护者解决阻断后恢复。

真实验收复跑（不得缺样本时造替代包；输出选新目录）：

```powershell
$env:PYTHONUTF8 = '1'
& $py -m unittest tests.test_catalog tests.test_pipeline.ContractTest -v
& $py -m tests.automation_acceptance --source-root 'D:\Downloads\baidunetdisk\chunmomo' --output work/automation-001-new
# 使用前述真实001本地构建，检查实际页面及HTTP三版本。
& $py -m tests.automation_browser --site-root dist/review-001 --report work/automation-browser-new.json --browser-executable 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
# 使用本机真实001任务，对远端队列执行真实并发写入冲突及恢复验收。
& $py -m tests.remote_queue_acceptance --report work/automation-cas-new.json
```

预期外层/原始分卷/源目录结果一致，47张/141附件，48扫/1排除，实际预算失败后恢复、重复检测及私有候选合并通过。浏览器预期 passed=true、threeVersionsHTTP200=true；需要 requirements-test.txt 中的 Playwright，找不到默认浏览器时可指定已安装 Edge/Chromium，路径无效先核实后换新报告重试，不模拟请求。远端CAS测试预期 staleWriterHTTP=409、CASRecovery=true，写入的仅为真实001任务的诊断元数据；网络/权限失败保留队列历史，恢复后换新报告重跑。公开候选及部署仍待许可，不能由私有合并结论推断。失败时保存 failed-attempt.json、result及原始回执，用新的输出目录复跑，不删除证据、不重跑既有像素专项。

## 高级操作与部署

日常使用菜单 01–09，高级诊断见菜单 10。需要修复已发布索引或进行独立本地预览时，可使用以下高级命令。先选定真实批次及对应工作目录，`--release` 使用实际已有的规范 Tag。

```powershell
$py = '.gallery/venv/Scripts/python.exe'
& $py -m gallery_hd --help
& $py -m gallery_hd check-index
& $py -m gallery_hd check-index --remote
& $py -m gallery_hd build --review --output dist/public-review-new
& $py -m http.server 8000 --bind 127.0.0.1 --directory dist/public-review-new
```

索引校验应返回 `valid:true`，远端核验失败时检查实际附件地址、摘要和限流信息，保留索引并恢复后重试。构建返回 `built:true`；输出已存在时换新目录，浏览器访问 http://127.0.0.1:8000/，Ctrl+C 结束预览。

手动修复使用 `index-release --batch <编号> --release <Tag>` 复用实际已有附件，或 `apply-index --candidate <路径> --album <编号>` 合并实际已通过远端核验的候选，必要时通过 `--work` 指定回执目录。成功返回 `phase:indexed` 或 `applied`；失败保留当前索引与回执，解决附件不一致或锁冲突后再试。完整参数通过相应子命令的 `--help` 查看。

正常云队列自动派发 Pages。仅修改前端代码时，提交、推送 main 并触发 Verify gallery 后，可在 Actions 中选择 **Deploy HD gallery to Pages**，对 main 手动运行，或执行：

```powershell
gh workflow run pages.yml --ref main
gh run list --workflow pages.yml --limit 5
```

Pages 会等待同一 SHA 的 CI 成功并核验远端索引。部署失败时查看对应运行日志，解决 CI、附件或权限问题后重新派发。实际上线以 [在线图库](https://menggou1.github.io/chunmomo-gallery-hd/) 的浏览器复验为准。历史手动流程及当时的验收证据见 [专项验收记录](acceptance/issue1.md)、[自动化](acceptance/automation.md) 和 [命名迁移](acceptance/release-naming.md)。

## 13 广告图片内容过滤

[高级操作与部署](#高级操作与部署) · [前端浏览器验收](#14-前端浏览器验收)

**已实现**　所有 `prepare` 入口（包括管理菜单和云端）默认在复制原件、生成缩略图/预览和索引之前执行内容过滤。配置中已有维护者提供的真实 `297.jpg` 指纹，图片本身不提交、不公开。文件可以改名或不存在；不根据文件名、尺寸或大小排除。SHA-256 精确匹配优先；感知识别同时核验两个 256 位哈希和颜色指纹。高置信度自动排除，疑似匹配进入报告并阻止本批次生成，等待人工决定。无广告目录正常完成；全广告目录明确返回无可发布图片，不产生正式索引。源文件始终只读。

**添加多个排除样本**　在本仓库 PowerShell 中执行。先由维护者指定真实样本，使用唯一规则 ID；重复 ID 会报错。只保存指纹，不复制样本。配置文件应保留在版本管理中；不要把样本路径或图片加入 Git。

**相邻重复图**　扫描和导入时还会检查图包标题中的唯一标称张数（例如 `40P`）。常规过滤后恰好多一张、相邻文件同编号且前者多一个点（如 `0018..jpg` / `0018.JPG`）、画面宽高比一致且局部差异通过阈值、只有一组高置信候选时，排除前一张。人工决定优先。无标称数、多个候选、普通连拍或命名不符合条件时保留图片，检查报告中的 `expected`、`countMismatch`、`adjacentCandidates` 和 `duplicateOf`。新图包仍走正常上传和处理流程。

```powershell
$py = '.gallery/venv/Scripts/python.exe'
$sample = Read-Host '真实图片目录（标题包含标称张数）'
& $py -m gallery_hd filter-scan $sample --report work/overlay-scan.json
$report = Get-Content work/overlay-scan.json -Raw -Encoding UTF8 | ConvertFrom-Json
$report | Select-Object scanned,expected,excluded,kept,countMismatch,adjacentCandidates
$report.records | Where-Object method -eq 'adjacent-overlay'
```

045 真实预览预期 `scanned=41, expected=40, excluded=1, kept=40`，第 18 张排除、第 19 张保留。若结果不符，保留报告和原包，在 `decisions` 中按真实源图 SHA-256 确认后换新报告路径及工作目录重跑。

已有公开相册使用 `hiddenOriginals` 按相册编号和原图 SHA-256 在站点构建时隐藏已确认的重复图。当前生效规则见 `filters/exclusions.json`。历史索引和 Release 附件保留。需要恢复展示时删除对应配置项并重新构建。若要重新生成编号连续的实际附件，应按新修订号重新导入原包。

**GitHub 工作流批量修复已发布相册（已实现）**　在 Actions 选择 **Repair duplicate overlay photos**，输入逗号分隔的编号或 `all`。默认 `apply=false` 仅扫描并输出报告；`apply=true` 重新下载核验候选，更新展示规则并触发正常 CI、Pages 流程。工作流只下载符合标称张数和唯一双点文件名候选条件的两张真实 Release 预览，核对大小、SHA-256 和局部差异，按索引中的第一张原图 SHA-256 生成规则。人工决定和已有生效的不同规则优先。扫描失败不会提交部分结果。

```powershell
$repo = 'menggou1/chunmomo-gallery-hd'
# 工作流进入 main 后，先扫描指定的相册。
gh workflow run repair-overlays.yml --repo $repo --ref main -f albums='010,012,013,019,022,028,045,046,047' -f apply=false
gh run list --repo $repo --workflow repair-overlays.yml --limit 5
# 查看扫描完成后的运行摘要。确认需要修复，再选择相册并实际应用。
gh workflow run repair-overlays.yml --repo $repo --ref main -f albums='010,012,013,019,022,028,045,046,047' -f apply=true
# 如需扫描所有已编入索引的相册，可将 albums 改为 all。
```

扫描报告中 `candidate` 表示符合自动修复条件，`already_hidden` 表示同一原图规则已存在，其余状态保留当前展示。应用时只提交 `filters/exclusions.json` 的变化。工作流使用普通非强制推送及与上传队列相同的并发组；并发提交导致推送失败时需重新运行。若提交成功但 CI/Pages 派发失败，可用相同参数重跑，已有规则不重复添加。恢复某一册展示时删除对应 `hiddenOriginals` 条目并按正常 CI/Pages 流程部署。实际显示以 Pages 部署成功及页面复验为准。

本地只读诊断可直接执行：

```powershell
& '.gallery/venv/Scripts/python.exe' -m gallery_hd.repair --albums 045 --report work/repair-scan.json
```

此命令读取本地 `catalog/index.json`，下载真实公开 Release 预览并输出同样的报告。如果该相册尚未同步至本地索引，先获取最新索引快照，通过 `--index` 指定其路径进行只读扫描。报告已存在时使用新文件名；网络中断或摘要不符时检查报告后恢复网络再试。维护者可对当前仓库索引使用 `--apply` 更新本地规则，后续按常规 Git 提交及部署流程生效。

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
$sourceLabel = Read-Host '输入真实来源标识，缺失时使用 unknown'
& $py -m gallery_hd --work work/filter-run2 prepare ([IO.Path]::GetDirectoryName($ad)) --batch 002 --source-label $sourceLabel
& $py -m gallery_hd --work work/filter-run2 verify --batch 002
```

预期 `prepared:true`，随后 `verified:local`。若只是恢复一张正常图片，图片数应增加 1，其他正常图片摘要应一致。若决定有误，删除对应 `decisions` 属性或改为相反决定，再在新工作目录重跑。准备失败的原工作目录可保留报告重试，但已有 `prepared` 的目录不覆盖。旧版含广告的回执会被当前规则阻止发布，应从原始资料重建，不能手改回执隐藏广告。

**检查索引**　先对涵盖实际来源的目录扫描，再检查本地或正式索引。

```powershell
& $py -m gallery_hd filter-check-index --report work/filter-run1/002.json --index catalog/index.json
& $py -m gallery_hd filter-check-index --report work/filter-run2/002/filter-report.json --index work/filter-run2/002/prepared/index.json
& $py -m gallery_hd check-index
```

通过输出 `filterIndexClean:true` 和 `checkedFingerprints`；含广告或待确认摘要时退出码 1，列出残留名称。此检查只覆盖该报告的原图摘要，不能推断未扫描来源或未知重编码版本；完整保证来自重新 `prepare` + `verify`。`check-index` 同时拒绝当前默认配置已知的精确广告摘要。恢复后的发布走正常队列，部署参见 [高级操作与部署](#高级操作与部署)。

## 14 前端浏览器验收

前端源码位于 `frontend/`，样式位于 `site/style.css`，TypeScript 编译结果提交到 `site/`。日常 Python 构建无需 Node。图片版式、标题入口或查看器修改后使用获准的真实样本验证实际页面和网络请求。

```powershell
$py = '.gallery/venv/Scripts/python.exe'
npm ci --ignore-scripts
npm run check:frontend
npm run build:frontend
& $py -m pip install -r requirements-test.txt
# dist/automation-001 是既有真实 001（47 张、141 个变体）本地验收站点。
# 如缺失，先按附录 A 从真实回执构建。每次选新的输出和报告路径。
Copy-Item -LiteralPath dist/automation-001 -Destination dist/layout-review-new -Recurse
Copy-Item -Path 'site/*' -Destination dist/layout-review-new -Force
& $py -m tests.automation_browser --site-root dist/layout-review-new --report work/layout-review-new.json --browser-executable 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
```

预期 `passed=True`、`threeVersionsHTTP200=True`、`titleLink=True`、`hoverLabelHidden=True`；`justifiedWidths` 记录桌面和手机视口，完整行应等高并两端对齐；全册统一计算分行，尽量填满末行，避免横图被压得过小。`allPhotosDecoded=True` 表示真实图片已经逐张滚动加载，截图不会遗漏尚未进入视口的图片。页面无横向溢出。图片在列表仅请求缩略图，查看器按需实际加载预览和原图。失败时保留报告，检查真实图片资源、浏览器路径、响应和布局，再用新报告重试。没有许可样本时标记待验收。可直接打开报告同名 PNG 查看浏览器实际截图。

主界面默认使用瀑布流，展示方式可切换为分页，每页 24 本相册。分页底部可前往首页、上一页、下一页、尾页，也可输入页码后点击跳转或按 Enter。搜索或修改排序时回到第一页。

使用当前真实公开索引验收分页（至少 49 本已有相册）：

```powershell
& $py -m gallery_hd build --output dist/pagination-review-new
& $py -m tests.pagination_browser --site-root dist/pagination-review-new --browser-executable 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
```

预期输出 `passed=True`、实际相册和页数、`realCoverHTTP200=True`，以及手机视口宽度。失败时检查实际索引、封面请求、浏览器路径和错误堆栈，修复后使用新输出目录重试；真实相册不足三页时标记为待验收。

历史逐像素对照保存于 [当时的验收记录](acceptance/ui-parity-resource-filter.md)。旧版布局与当前响应式优化存在预期差异，当前验收以上述真实页面和布局断言为准。

## 15 Release 命名规范与迁移

相册标题自动取过滤后保留图片最深公共目录名。归档根目录仅散放图片且无具名文件夹时会拒绝导入，应使用真实具名原包或实际图片目录。附件根据保留图片的自然顺序编号，原图、预览和缩略图共用同一序号。

| 资源 | 文件名示例 |
| --- | --- |
| 原图 | `001-original.jpg` |
| 预览 | `001-preview.webp` |
| 缩略图 | `001-thumbnail.webp` |

相册 Release Tag 为 `album-<相册ID>-hd-v<修订号>`。内容改变使用下一修订号，保留历史附件及索引；同名同摘要附件可复用，同名不同内容停止并保留记录。日常自动发布、索引、部署由队列处理。旧摘要命名索引保持读取兼容，新发布遵循编号规则。

默认发布只自动清理确认的零字节 starter。菜单 06 的公开发布另支持下述本地恢复策略，普通云端任务不受影响。

### 菜单 06 发布与恢复

1. 在仓库根目录启动管理工具。确认 GitHub CLI 已登录有 Release、main 写入和 Actions 调度权限的维护账号，ExifTool 及视频工具已就绪。
2. 初次处理选择 06 → 1，指定原包任务并输入密码文件路径。已有本地核验结果时直接进入 06 → 2，不需要再次解压或输入密码。
3. 在 **发布已核验任务或续传** 选择一个序号，核对路径和附件数。输入完整相册编号确认公开，回车取消。保留原包，公开的是生成的附件。首次使用规范标签 album-编号-hd-v1，续传沿用批次标签。
4. 等待附件核验、独立候选生成、索引提交、Verify 和 Pages。成功输出 release、commit、verify、pages。菜单 03 可查看发布阶段，已上线项不再列入待发布列表。工具通过 GitHub API 提交到最新 main，不覆盖本地工作区。需要同步时在干净的 main 执行 git pull --ff-only。
5. 中断或达到 6 小时预算后，从 06 → 2 重新选择同一任务。已上传且摘要匹配的附件会复用。限流按提示等待，云端写任务活动时等它结束，工作流失败时先检查运行链接。不同内容的同编号索引、已上传但摘要不符、缺失本地附件或回执不一致都会停止，请保留现场核对，不要另建 Release。菜单 05 不负责这类任务。

```powershell
.\manage.ps1
# 也可用 CLI 直接完成同一流程
$py = '.\.gallery\venv\Scripts\python.exe'
$items = (& $py -m gallery_hd queue disk | ConvertFrom-Json).publishCandidates
$items | Format-List album,assets,prepared,id,publication
$id = (Read-Host '输入确认公开的单个完整任务 ID，回车取消').Trim()
if ($id -and $id -cin $items.id) {
    & $py -m gallery_hd --max-write-gib 16 queue publish-local --job $id --transfer-seconds 21600
}
```

异常恢复仅处理本次清单中同名的 starter。非零项须无远端摘要，本地附件与独立恢复副本均通过大小和 SHA-256 核验，回执保存在批次上级 recovery/标签/附件ID。按 ID 重查状态、时间、大小、摘要、名称未变后才删除并补传。每轮单附件最多尝试 3 次，连接中断或 HTTP 408、500、502、503、504 后重新查询。启用恢复时，连续中断会等待 60 秒，再补传一轮。菜单发布对暂时性网络故障最多启动 3 次完整流程，共用时间预算，失败详情输出到终端。若清理后断线，下一次按远端实际状态续跑。

CLI 前须将仓库 .gallery/tools 下 ExifTool 和 FFmpeg 的可执行文件目录加入 PATH，菜单会自动查找。仅需上传并生成独立候选的高级操作如下。预期输出 phase 为 indexed，此处只代表候选已写入。失败后使用相同目录和标签重试，继续上线仍可使用 06 → 2。

```powershell
# $item 为上面已核实的本地候选任务
$item = $items | Where-Object id -eq $id
if ($item) {
    $work = Split-Path $item.prepared -Parent
    $tag = "album-$($item.album)-hd-v1"  # 已有标签时沿用 state.json 的 release
    & $py -m gallery_hd --work $work --max-seconds 3600 publish --batch $item.album --release $tag --index "$work/candidate$($item.album).json" --recover-starters
}
```


需要恢复历史索引时，先从 Git 读取当时的完整索引至独立文件，再确认实际附件及格式，复核当前过滤规则，按 [高级操作与部署](#高级操作与部署) 处理。002 的具体迁移、下载验证及失败记录见 [命名迁移验收](acceptance/release-naming.md)。

## 图片元数据净化与历史迁移

新处理批次在高清暂存副本上使用 ExifTool 逐值检查 EXIF、IPTC、XMP，包括 Windows 属性页的 XPKeywords（标记）和 XPComment（备注）。确认的异常值为 `孔雀海：kongque.org` 和 `kongque.org`，允许首尾空白及大小写差异。完整字段或列表成员命中才删除命中项；与其他文字混合、重复字段、无法证明编码数据一致的图片进入人工复核。无命中时高清附件保留源图片字节。预览和缩略图照常生成。净化前后记录 `sourceSHA256`、`sourceBytes`、`metadataRemoved` 和 `variants.original.sha256`、`bytes`，索引 `original` 仍指向默认高清下载附件。源压缩包及历史版本长期保留。

### 历史相册扫描和正式修复

[repair-metadata.yml](../.github/workflows/repair-metadata.yml) 从 GitHub 的 `main` 读取正式索引。它核对已发布 Release 中每个附件的状态、URL、大小及 SHA-256，并实际下载校验全部原件、预览和缩略图。旧附件若未提供 API 摘要，以实际下载字节和正式索引的 SHA-256 核对。只扫描图片高清附件的元数据。视频及其派生物按原字节校验。可指定逗号分隔的相册编号或 `all`。默认 `scan` 为只读模式，`repair` 使用 `gallery-publish` 环境并与图库其他写工作流串行。

```powershell
gh workflow run repair-metadata.yml --ref main -f albums=002,022 -f mode=scan
gh workflow run repair-metadata.yml --ref main -f albums=002 -f mode=repair
gh run list --workflow repair-metadata.yml
```

列表应出现运行记录。确认维护者拥有所选相册的分发许可后再使用正式模式。检查产物 `metadata-checkpoint-<attempt>` 的 `result.json` 和 `scans/<相册>.json`。只读模式预期为 `scanned`，报告记录实际核验的附件数、图片命中和待复核数。正式模式仅对有命中且无待复核图片的相册创建新版 Release。无命中为 `no_hits`，不会发版或上传附件。索引成功更新为 `indexed`，报告包含 Release 和索引提交。工作流随后触发既有 CI 和 Pages，部署结果须在对应运行中确认。

正式模式会查找现有、符合命名规范且有实际附件的原包草稿。找到时下载并核对实际原包的大小和 SHA-256，再解包检查正式索引中每个媒体的名称、大小和摘要。无需历史云端任务登记。若有多个不同摘要的原包，请先确认相册对应的真实来源，可在单册运行中通过 `source_tag` 指定已存在的 `source-<相册>-<SHA256>` 草稿。使用 `gallery-publish` 环境中的 `ARCHIVE_PASSWORD` 解包。找不到原包时记为 `sourceArchive.status: unavailable`，继续处理。

无原包的相册先将已下载并校验的全部历史附件备份到独立公开 Release `metadata-backup-<相册基线SHA256>`。备份只含本相册原有公开附件，文件名按序号和变体命名。备份与新版均核对远端附件清单、上传状态、大小和 SHA-256，并通过实际公开 HTTPS 下载再次核验。正式索引中的 `metadataRepairRecovery` 记录原包核验状态或独立备份标签。图片的 `historicalMetadata` 单独记录净化前历史发布附件的大小、SHA-256 和命中项，现有 `sourceSHA256` 等原件回执保持原值。新版附件全部核验后才合并索引，保留媒体 ID、名称、顺序、缩略图、预览、视频和现有排除规则。旧 Release 与现存原包继续保留。

网络中断或达到运行预算时先查看失败日志和检查点。当前相册指纹及净化版本相同的已扫描附件可续用。恢复时指定上一次运行 ID 和尝试序号，可从扫描切换为正式修复。以下 PowerShell 示例选取上一次运行的检查点。

```powershell
$run = gh run list --workflow repair-metadata.yml --limit 1 --json databaseId,attempt | ConvertFrom-Json
gh run download $run.databaseId --name "metadata-checkpoint-$($run.attempt)" --dir work/metadata-checkpoint
gh workflow run repair-metadata.yml --ref main -f albums=all -f mode=repair -f "resume_run=$($run.databaseId)" -f "resume_attempt=$($run.attempt)"
```

按日志或 GitHub 限流等待时间恢复。重跑会复用归属及摘要相符的已上传附件。若存在不完整的占位项、摘要不一致、外来附件或版本归属冲突，保留现场并请维护者核查。目标相册已变化时使用新索引重新扫描，其他相册并发入库由 main 的非强制更新保护。检查点保留 30 天，过期可重新扫描，正式索引及远端备份不依赖该产物。如果索引已提交但部署未触发，使用同一检查点恢复；检查点不可用时，对正式索引完成校验后通过既有发布入口运行 `verify.yml` 和 `pages.yml`。恢复历史附件时从正式索引的 Git 历史取得记录的基线相册，按该清单逐个验证备份大小和 SHA-256 后再使用。

### Windows 本地预检

将 [ExifTool](https://exiftool.sourceforge.net/install.html) 解压到本仓库 `.gallery/tools`，将 `exiftool(-k).exe` 重命名为 `exiftool.exe`，保留同目录的 `exiftool_files`。需要支持 `ImageDataHash` 和 SHA-256 的版本。若当前环境没有 `GH_TOKEN`，通过已登录的 GitHub CLI 读取 Release API。

```powershell
$env:Path = "$PWD\.gallery\tools\exiftool-13.71_64;$env:Path"
$py = '.\.gallery\venv\Scripts\python.exe'
exiftool -ver
& $py -m gallery_hd --work work/metadata-scan-new --max-write-gib 8 --max-seconds 1800 metadata-scan --albums 002 --report work/metadata-scan-new/report.json
& $py -m gallery_hd --work work/metadata-stage-new --max-write-gib 8 --max-seconds 1800 metadata-prepare-repair --batch 002 --scan-report work/metadata-scan-new/report.json
& $py -m gallery_hd --work work/metadata-stage-new verify --batch 002
& $py -m gallery_hd --work work/metadata-remote-scan --max-write-gib 8 --max-seconds 1800 metadata-repair --albums 002
```

`metadata-scan` 读取本地索引快照，输出 `scanned`（资产数）、`matched`（图片数）和 `review`。报告默认在显式指定路径，恢复使用同一工作目录和新报告路径。`metadata-prepare-repair` 只生成本地批次，预期 `status: prepared`，无命中时为 `no_hits`。已有本地原包时，为该命令追加 `--source-archive`、`--source-bytes` 和 `--source-sha256`，可通过 `--password-file` 提供密码。参数须使用已有真实原包及可信记录。源包缺失时预期 `sourceArchive.status: unavailable`，本地历史附件另存于批次 `historical-attachments`。`verify` 应返回 `verified: local`。工作目录内文件校验不一致时保留失败目录并另建工作目录。最后一个命令读取 GitHub 正式索引并以只读模式运行工作流的扫描入口。正式发布从工作流启动。验收证据见 [元数据专项验收](acceptance/metadata.md)。

## 混合媒体专项验收

当前支持原包中的 MP4 视频与 JPEG、PNG、WebP 静态图片共同排序。视频原件逐字节保留，使用 FFmpeg 生成 H.264/AAC MP4 可播放预览与 WebP 封面；原件、预览、封面分别核验大小、SHA-256 和尺寸，记录视频时长。视频原件不进入图片广告指纹及图片元数据净化流程，图片继续采用现有过滤和净化机制。前端点击视频封面打开带原生控制条的播放器，默认下载原视频。其他视频容器待真实样本验收。

Windows：从 [FFmpeg 下载页](https://ffmpeg.org/download.html) 选择链接的 Windows Essentials 发行版。核对发布的 SHA-256 后将工具完整解压在 `.gallery/tools/ffmpeg-<版本>`；本地管理工具自动发现其中的 `bin/ffmpeg.exe` 与 `bin/ffprobe.exe`。本次安装的 FFmpeg 9.1 目录为 `.gallery/tools/ffmpeg-9.1-verified`。

```powershell
$env:Path = "$PWD\.gallery\tools\ffmpeg-9.1-verified\bin;$PWD\.gallery\tools\exiftool-13.71_64;$env:Path"
ffmpeg -version
ffprobe -version
$py = '.\.gallery\venv\Scripts\python.exe'
& $py -m gallery_hd --work work/video-106-acceptance/prepared --max-write-gib 8 --max-seconds 1800 prepare work/video-106-acceptance/source.7z --batch 106 --source-label $sourceLabel --password-file $passwordFile
& $py -m gallery_hd --work work/video-106-acceptance/prepared --max-write-gib 8 --max-seconds 1800 verify --batch 106
& $py -m gallery_hd --work work/video-106-acceptance/prepared --max-write-gib 8 --max-seconds 1800 build --batch 106 --output work/video-106-acceptance/site
```

预期本地 `prepare` 生成包含视频时长、类型与三种附件的回执，`verify` 返回 `verified: local`，本地预览站点能够实际播放、暂停、定位并下载原视频，下载摘要匹配原件。`$sourceLabel` 使用原任务登记的来源标识，`$passwordFile` 使用本机保留的单行密码文件。密码、依赖、格式、解码或时间预算出现错误时，保留原包与失败记录，使用正确密码或恢复工具后重新准备，禁止公开发布失败批次。106 已按此流程通过本地验收，使用正常 `queue resume` 恢复并完成线上验收，记录见 [视频专项验收](acceptance/video.md)。

真实浏览器验收入口（仅使用正常处理流程产生的已授权实际视频）如下。测试从本机 HTTP 服务读取真实视频字节并支持 HTTP Range，验证实际加载、播放进度、暂停、定位、320/390/1280 px 预览及原视频下载 SHA-256。网络、解码或下载失败保留真实结果，修复后使用新报告路径复跑。

```powershell
& $py -m tests.video_browser --site-root work/video-106-acceptance/site --album 106 --browser-executable 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe' --report work/video-106-acceptance/browser.json
```

预期 `Real browser video acceptance passed: <视频数量>`；报告包含视频时长、实际定位位置、下载摘要、HTTP 请求及页面异常记录。线上验收用相册路由直接打开目标相册，避免首页分批加载影响定位。

上线后使用实际 Pages 地址和当时的正式索引复验视频，例：

```powershell
& $py -m tests.video_browser --site-url https://menggou1.github.io/chunmomo-gallery-hd/ --index catalog/index.json --album 106 --browser-executable 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe' --report work/video-106-acceptance/online-browser.json
```

该报告对实际 Release 重定向和视频 Range 请求进行验收，记录的网络地址不包含签名查询参数。
