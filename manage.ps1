param(
    [ValidateSet('Menu', 'Check', 'Status', 'Install')]
    [string] $Action = 'Menu'
)
$ErrorActionPreference = 'Stop'
$GalleryRoot = $PSScriptRoot
$VenvPython = Join-Path $GalleryRoot '.gallery/venv/Scripts/python.exe'
# Prefer the local ExifTool installation when the system PATH has no copy.
if (-not (Get-Command exiftool -ErrorAction SilentlyContinue)) {
    $ExifToolDirectory = Get-ChildItem (Join-Path $GalleryRoot '.gallery/tools') -Directory -ErrorAction SilentlyContinue |
        Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'exiftool.exe') } |
        Sort-Object Name -Descending | Select-Object -First 1
    if ($ExifToolDirectory) { $env:Path = "$($ExifToolDirectory.FullName);$env:Path" }
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue) -or -not (Get-Command ffprobe -ErrorAction SilentlyContinue)) {
    $FFmpegDirectory = Get-ChildItem (Join-Path $GalleryRoot '.gallery/tools') -Directory -ErrorAction SilentlyContinue |
        Where-Object { (Test-Path -LiteralPath (Join-Path $_.FullName 'bin/ffmpeg.exe')) -and
                       (Test-Path -LiteralPath (Join-Path $_.FullName 'bin/ffprobe.exe')) } |
        Sort-Object Name -Descending | Select-Object -First 1
    if ($FFmpegDirectory) { $env:Path = "$(Join-Path $FFmpegDirectory.FullName 'bin');$env:Path" }
}
$env:PYTHONUTF8 = '1'
$OutputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$env:PYTHONIOENCODING = 'utf-8'
if ([Console]::IsInputRedirected) { [Console]::InputEncoding = [Text.UTF8Encoding]::new($false) }

function Initialize-Environment {
    if (-not (Test-Path -LiteralPath $VenvPython)) {
        & py -3.11 -m venv (Join-Path $GalleryRoot '.gallery/venv')
        if ($LASTEXITCODE -ne 0) { throw '请安装 Python 3.11 后重试。' }
    }
    & $VenvPython -m pip install -r (Join-Path $GalleryRoot 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw '依赖安装中断。恢复网络后以 -Action Install 重试。' }
    & $VenvPython -m pip check
    if ($LASTEXITCODE -ne 0) { throw '依赖不完整，请重试安装。' }
}
function Invoke-Gallery([string[]] $Arguments) {
    $before = $null
    if ($Arguments -contains 'upload' -or $Arguments -contains 'retry') {
        $before = @{}
        $snapshot = Invoke-GalleryJson @('queue', 'status')
        foreach ($task in $snapshot.tasks) { $before[$task.id] = ($task | ConvertTo-Json -Depth 30 -Compress) }
    }
    # Capture only stdout. Native stderr stays attached to the terminal.
    $raw = & $VenvPython -u -m gallery_hd @Arguments
    if ($LASTEXITCODE -ne 0) { throw '操作未完成，请查看上方原因和队列状态后恢复。' }
    $result = ($raw -join "`n") | ConvertFrom-Json
    if ($result) {
        if ($result.outcomes) {
            $result.outcomes | Group-Object action | ForEach-Object { Write-Host ("{0}：{1} 项" -f $_.Name, $_.Count) }
            $result.outcomes | Select-Object album,action,status,reason,retryAfter,transferAttempted | Format-Table -Wrap | Out-Host
        }
        if ($result.PSObject.Properties.Name -contains 'retried') {
            Write-Host ("本次重试 {0} 个任务。" -f @($result.retried).Count)
            Show-TaskTable @($result.retried)
        } elseif ($result.tasks -and $null -ne $before) {
            $changed = @($result.tasks | Where-Object { $before[$_.id] -ne ($_ | ConvertTo-Json -Depth 30 -Compress) })
            Write-Host ("本次涉及 {0} 个本地任务。" -f $changed.Count)
            Show-TaskTable $changed
        } elseif ($result.PSObject.Properties.Name -contains 'tasks') { Write-Host '本次无任务变化。' }
        elseif ($result.PSObject.Properties.Name -contains 'results') {
            Write-Host ("本地处理并核验 {0} 个任务。" -f @($result.results).Count)
            $result.results | Format-Table id,verified,assets | Out-Host
        }
        elseif ($result.PSObject.Properties.Name -contains 'failure') { Write-Host ("失败：{0}" -f $result.failure) }
        else {
            foreach ($prop in $result.PSObject.Properties) {
                if ($prop.Value -isnot [array] -and $prop.Value -isnot [System.Management.Automation.PSCustomObject]) { Write-Host ("{0}：{1}" -f $prop.Name, $prop.Value) }
            }
        }
    }
}
function Invoke-GalleryJson([string[]] $Arguments, [string] $InputText) {
    if ($PSBoundParameters.ContainsKey('InputText')) {
        $raw = $InputText | & $VenvPython -u -m gallery_hd @Arguments
    } else {
        $raw = & $VenvPython -u -m gallery_hd @Arguments
    }
    if ($LASTEXITCODE -ne 0) { throw '操作未完成；已保留当前输入及原始文件，请按提示恢复。' }
    return (($raw -join "`n") | ConvertFrom-Json)
}
function ConvertTo-AlbumId([string] $Value) {
    $number = [long]0
    if ($Value -notmatch '^[0-9]+$' -or -not [long]::TryParse($Value, [ref]$number) -or $number -lt 1) { return $null }
    return $number.ToString('D3', [Globalization.CultureInfo]::InvariantCulture)
}
function Get-ReferenceAlbum([string] $Path) {
    $match = [regex]::Match([IO.Path]::GetFileName($Path), '[0-9]+')
    if (-not $match.Success) { return $null }
    return ConvertTo-AlbumId $match.Value
}
function Read-AlbumId {
    while ($true) {
        $raw = (Read-Host '请输入实际相册编号（可输入 35，自动规范为 035；回车取消当前文件）').Trim()
        if (-not $raw) { return $null }
        $album = ConvertTo-AlbumId $raw
        if ($album) { return $album }
        Write-Host '编号必须是大于 0 的纯数字，请重新输入。' -ForegroundColor Yellow
    }
}
function Select-Archives([bool] $Multiple) {
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $picker = New-Object System.Windows.Forms.OpenFileDialog
        $picker.Title = '选择原始压缩包（保留原文件名）'
        $picker.Filter = '源压缩包|*.gz;*.7z;*.001|所有文件|*.*'
        $picker.Multiselect = $Multiple
        if ($picker.ShowDialog() -eq 'OK') { return $picker.FileNames }
        return @()
    } catch {
        $path = (Read-Host '文件选择器不可用，请输入原始文件完整路径').Trim('"')
        if ($path) { return @($path) }
        return @()
    }
}
function Upload-Archives([bool] $Multiple) {
    $files = @(Select-Archives $Multiple)
    if ($files.Count -eq 0) { return }
    $selectedJobs = @()
    foreach ($file in $files) {
        try {
            $fullPath = [IO.Path]::GetFullPath($file)
            $reference = Get-ReferenceAlbum $fullPath
            Write-Host ''
            Write-Host ("文件名：{0}" -f [IO.Path]::GetFileName($fullPath))
            Write-Host ("完整路径：{0}" -f $fullPath)
            if ($reference) { Write-Host ("文件名识别编号（仅供参考）：{0}" -f $reference) }
            else { Write-Host '文件名中没有可识别的数字编号（仅供参考）。' }
            $album = Read-AlbumId
            if (-not $album) { Write-Host '已取消当前文件；继续处理下一文件。'; continue }
            if (-not $reference) {
                Write-Host '无法从文件名提取参考编号，不能核实资源身份；跳过当前文件。' -ForegroundColor Yellow
                continue
            }
            if ($album -ne $reference) {
                Write-Host ("手动编号 {0} 与文件名参考编号 {1} 不同。" -f $album, $reference) -ForegroundColor Yellow
                $identity = (Read-Host '请核实此文件的真实资源身份；确认编号正确后输入 1，取消输入 0').Trim()
                if ($identity -ne '1') { Write-Host '已取消当前文件；继续处理下一文件。'; continue }
            }
            $arguments = @('--max-seconds', '3600', 'queue', 'add', $fullPath, '--album', $album)
            if ($album -ne $reference) { $arguments += '--confirm-identity' }
            $result = Invoke-GalleryJson $arguments
            $entry = $result.enqueued[0]
            if ($entry.rejected) {
                Write-Host ("当前文件未登记：{0}" -f $entry.rejected) -ForegroundColor Yellow
                continue
            }
            Write-Host ("相册 {0} 已加入本地上传队列。" -f $album) -ForegroundColor Green
            $selectedJobs += $entry.job.id
        } catch {
            Write-Host ('当前文件未完成，原文件保留；继续下一文件：' + $_.Exception.Message) -ForegroundColor Yellow
        }
    }
    if ($selectedJobs.Count -gt 0) {
        Invoke-Gallery (@('queue', 'upload', '--transfer-seconds', '21600', '--upload-jobs') + $selectedJobs)
        Write-Host 'queued 且存在 remoteVerifiedAt 表示源包核验及队列登记成功。失败项请保留原件。'
    }
}
$TaskStates = @{
    registered='待上传'; uploading='上传中'; staged='远端核验通过'; queued='云端已排队'
    processing='云端处理中'; local_processing='本地预处理中'; prepared='本地预处理已核验'; failed='失败'; blocked='已阻断'
    completed_private='非公开处理完成'; pending_index='等待提交索引'; done='索引已提交'
    oversize='超大包'; multipart='原始分卷'; paused='已暂停'
}
function Get-TaskState($Task) {
    if ($Task.status -eq 'prepared' -and $Task.publication.phase) {
        $phases = @{uploading='发布中或待续传'; verified='附件已核验，待提交'; indexed='已提交，待验证'; deploying='待部署'; deployed='已上线'}
        if ($phases.ContainsKey($Task.publication.phase)) { return $phases[$Task.publication.phase] }
    }
    if ($Task.status -eq 'processing' -and -not $Task.cloud -and -not $Task.staging -and -not $Task.remoteVerifiedAt) {
        return '旧版本地预处理（可能已中断）'
    }
    if ($TaskStates.ContainsKey($Task.status)) { return $TaskStates[$Task.status] }
    return $Task.status
}
function Publish-LocalSelection([string[]] $QueueOptions = @()) {
    $disk = Invoke-GalleryJson (@('queue','disk') + $QueueOptions)
    $jobs = @($disk.publishCandidates)
    if (-not $jobs.Count) { Write-Host '没有待发布的本地核验任务。'; return }
    for ($i = 0; $i -lt $jobs.Count; $i++) {
        $job = $jobs[$i]
        Write-Host ('{0}. 编号 {1}  {2} 个附件  {3}  {4}' -f ($i+1), $job.album, $job.assets, (Get-TaskState $job), $job.prepared)
    }
    $n = 0
    if (-not [int]::TryParse((Read-Host '输入一个序号，回车取消'), [ref]$n) -or $n -lt 1 -or $n -gt $jobs.Count) { return }
    $job = $jobs[$n-1]
    Write-Host '将公开附件、提交 main 索引并部署 Pages。保留原包，备份后自动替换异常 starter。'
    if ((Read-Host ("输入相册编号 {0} 确认，回车取消" -f $job.album)).Trim() -ne $job.album) { return }
    try {
        Invoke-Gallery (@('--max-write-gib','16','queue','publish-local','--transfer-seconds','21600','--job',$job.id) + $QueueOptions)
    } catch {
        Write-Host '未确认上线。请根据上方错误排查，恢复后从 06 → 2 选择同一任务续跑。'
        throw
    }
}
function Invoke-LocalSelection([string[]] $QueueOptions = @()) {
    $disk = Invoke-GalleryJson (@('queue','disk') + $QueueOptions)
    $jobs = @($disk.localCandidates)
    if (-not $jobs.Count) { Write-Host '没有可本地处理的超大包或原始分卷。'; return }
    Write-Host ('可用空间 {0:N2} GiB。仅在本机处理，不上传、不拆包。' -f ($disk.freeBytes / 1GB))
    for ($i = 0; $i -lt $jobs.Count; $i++) {
        $job = $jobs[$i]
        Write-Host ('{0}. 编号 {1}  {2:N2} MiB  {3}  {4}' -f ($i+1), $job.album, ($job.size / 1MB), (Get-TaskState $job), $job.source)
    }
    $choice = (Read-Host '选择序号（多个用逗号或空格分隔，0 或回车返回）').Trim()
    if (-not $choice -or $choice -eq '0') { return }
    $ids = @()
    foreach ($part in ($choice -split '[,，\s]+')) {
        $n = 0
        if ($part -notmatch '^[0-9]+$' -or -not [int]::TryParse($part, [ref]$n) -or $n -lt 1 -or $n -gt $jobs.Count) {
            Write-Host '序号无效，已取消全部选择。'; return
        }
        $job = $jobs[$n-1]
        if ($ids -notcontains $job.id) {
            $ids += $job.id
            Write-Host ("已选 {0}  {1}" -f $job.album, $job.source)
        }
    }
    if ((Read-Host '输入 1 确认本地预处理，其他输入取消').Trim() -ne '1') { return }
    $passwordFile = (Read-Host '密码文件完整路径，回车取消').Trim().Trim('"')
    if (-not $passwordFile) { return }
    Invoke-Gallery (@('--max-write-gib','16','--max-seconds','3600','queue','local') + $QueueOptions + @('--password-file',$passwordFile,'--local-jobs') + $ids)
}
function Show-TaskTable($Tasks) {
    @($Tasks) | Select-Object @{n='编号';e={$_.album}}, @{n='状态';e={Get-TaskState $_}},
        @{n='照片';e={$_.photos}}, @{n='失败原因';e={$_.failure}} | Format-Table -Wrap | Out-Host
}
function Show-Queue([bool] $Browse = $true) {
    & $VenvPython -u -m gallery_hd queue cloud-status > $null
    if ($LASTEXITCODE -ne 0) { Write-Host '云端暂不可用，以下显示本地保留进度。' }
    $queue = Invoke-GalleryJson @('queue', 'status')
    $tasks = @($queue.tasks)
    Write-Host ("任务总数：{0}" -f $tasks.Count)
    foreach ($group in ($tasks | Group-Object { "$(Get-TaskState $_) ($($_.status))" } | Sort-Object Name)) {
        Write-Host ("{0}：{1}" -f $group.Name, $group.Count)
    }
    Write-Host '最近 10 个任务（按登记顺序）：'
    Show-TaskTable @($tasks | Select-Object -Last 10)
    if ($queue.metadata.dispatch.status -eq 'failed') { Write-Host ('最近云端触发失败：' + $queue.metadata.dispatch.reason) }
    if (-not $Browse) { return }
    while ($true) {
        $choice = (Read-Host '筛选：状态 S / 编号 A / 全部分页 P / 返回回车').Trim().ToUpperInvariant()
        if (-not $choice) { return }
        $filtered = @($tasks)
        if ($choice -eq 'S') { $status = (Read-Host '输入状态代码（如 failed）').Trim(); $filtered = @($tasks | Where-Object { $_.status -eq $status }) }
        elseif ($choice -eq 'A') { $album = ConvertTo-AlbumId ((Read-Host '输入相册编号').Trim()); $filtered = @($tasks | Where-Object { $_.album -eq $album }) }
        elseif ($choice -ne 'P') { Write-Host '请输入 S、A、P 或回车。'; continue }
        [array]::Reverse($filtered)
        $pages = [Math]::Max(1, [Math]::Ceiling($filtered.Count / 20))
        $page = 1
        while ($true) {
            Write-Host ("共 {0} 条，第 {1}/{2} 页，每页 20 条。" -f $filtered.Count, $page, $pages)
            Show-TaskTable @($filtered | Select-Object -Skip (($page - 1) * 20) -First 20)
            $nav = (Read-Host 'N 下一页 / B 上一页 / 页码 / 回车返回').Trim().ToUpperInvariant()
            if (-not $nav) { break }
            if ($nav -eq 'N' -and $page -lt $pages) { $page++ }
            elseif ($nav -eq 'B' -and $page -gt 1) { $page-- }
            else { $number = 0; if ([int]::TryParse($nav, [ref]$number) -and $number -ge 1 -and $number -le $pages) { $page = $number } }
        }
    }
}
function Show-Cloud([bool] $Manage = $true) {
    $state = Invoke-GalleryJson @('queue', 'cloud-status')
    $repo = $state.repositoryState
    Write-Host ("当前 main：{0}" -f $repo.mainSHA)
    foreach ($item in @(@('最新 CI', $repo.latestCI), @('最新 Pages', $repo.latestPages))) {
        if ($item[1]) { Write-Host ("{0}：{1} / {2}，提交 {3}，{4}" -f $item[0], $item[1].status, $item[1].conclusion, $item[1].head_sha, $item[1].html_url) }
        else { Write-Host ("{0}：无记录" -f $item[0]) }
    }
    $pending = @($state.deployments.PSObject.Properties | Where-Object { $_.Value.status -ne 'deployed' })
    Write-Host ("未完成部署：{0}" -f $pending.Count)
    $pending | Select-Object @{n='提交';e={$_.Name}}, @{n='状态';e={$_.Value.status}}, @{n='结论';e={$_.Value.conclusion}} | Format-Table | Out-Host
    if (-not $Manage) { return }
    $choice = (Read-Host '云端任务：P 暂停 / R 恢复 / 回车返回').Trim().ToUpperInvariant()
    if ($choice -in @('P','R')) {
        $jobs = @($state.jobs.PSObject.Properties | ForEach-Object { $_.Value })
        for ($i = 0; $i -lt $jobs.Count; $i++) { Write-Host ('{0}: {1} {2} {3}' -f ($i+1), $jobs[$i].album, $TaskStates[$jobs[$i].status], $jobs[$i].id) }
        $selection = (Read-Host '输入相册编号，或 #列表序号').Trim()
        $job = $null
        if ($selection -match '^#([0-9]+)$' -and [long]$Matches[1] -ge 1 -and [long]$Matches[1] -le $jobs.Count) { $job = $jobs[[int]$Matches[1]-1].id }
        else { $matchesByAlbum = @($jobs | Where-Object album -eq (ConvertTo-AlbumId $selection)); if ($matchesByAlbum.Count -eq 1) { $job = $matchesByAlbum[0].id } else { Write-Host '编号不存在或对应多个任务，请使用 #列表序号。' } }
        if ($job) { $operation = if ($choice -eq 'P') { 'pause' } else { 'resume' }; Invoke-Gallery @('queue', $operation, '--job', $job) }
    }
}
function Show-Diagnostics {
    $choice = (Read-Host '完整 JSON：1 本地队列 / 2 云端与部署 / 3 历史草稿 / 回车返回').Trim()
    if ($choice -eq '1') { & $VenvPython -m gallery_hd queue status }
    elseif ($choice -eq '2') { & $VenvPython -m gallery_hd queue cloud-status }
    elseif ($choice -eq '3') {
        $rawAlbum = (Read-Host '输入相册编号，回车查询全部').Trim()
        if ($rawAlbum) {
            $album = ConvertTo-AlbumId $rawAlbum
            if (-not $album) { Write-Host '编号无效。'; return }
            & $VenvPython -m gallery_hd queue draft-diagnose --album $album
        } else { & $VenvPython -m gallery_hd queue draft-diagnose }
    }
    if ($choice -in @('1','2','3') -and $LASTEXITCODE -ne 0) { throw '诊断读取失败。' }
}
function Show-Cleanup {
    Invoke-Gallery @('queue', 'disk')
    Show-Queue $false
    Write-Host '先实际下载保留的远端原包，核验独立恢复来源；未明确确认不会删除源文件。'
    $raw = & $VenvPython -m gallery_hd queue status
    if ($LASTEXITCODE -ne 0) { throw '队列读取失败。' }
    $jobs = @(($raw | ConvertFrom-Json).tasks | Where-Object { $_.staging -and -not $_.cleanupEvidence.deleted })
    for ($i = 0; $i -lt $jobs.Count; $i++) { Write-Host ("{0}. 相册 {1}：{2}" -f ($i+1), $jobs[$i].album, $jobs[$i].source) }
    $number = 0
    if (-not [int]::TryParse((Read-Host '选择列表序号（回车返回）'), [ref]$number) -or $number -lt 1 -or $number -gt $jobs.Count) { return }
    $job = $jobs[$number-1].id
    Invoke-Gallery @('--max-seconds', '3600', 'queue', 'cleanup-check', '--job', $job)
    $confirm = Read-Host '证据已登记。确认仅删除上方下载副本请输入 删除，否则返回'
    if ($confirm -ceq '删除') {
        Invoke-Gallery @('--max-seconds', '3600', 'queue', 'cleanup', '--job', $job, '--confirm', $job)
    }
}
Push-Location -LiteralPath $GalleryRoot
try {
    if ($Action -eq 'Install') { Initialize-Environment; return }
    if (-not (Test-Path -LiteralPath $VenvPython)) { Initialize-Environment }
    if ($Action -eq 'Check') {
        & $VenvPython -m pip check
        Invoke-Gallery @('queue', 'disk')
        return
    }
    if ($Action -eq 'Status') { Show-Queue $false; return }
    do {
        Write-Host @'

Chunmomo Gallery HD
01 上传源压缩包（自动公开处理后的图片）
02 批量上传（自动公开处理后的图片）
03 队列概览与查询
04 云端队列管理
05 重试失败任务
06 超大压缩包处理
07 索引与部署状态
08 磁盘空间及安全清理
09 操作手册
10 高级诊断 JSON
00 退出
'@
        $selection = (Read-Host '选择').Trim()
        try {
            switch ($selection) {
                { $_ -in '01','1' } { Upload-Archives $false }
                { $_ -in '02','2' } { Upload-Archives $true }
                { $_ -in '03','3' } { Show-Queue }
                { $_ -in '04','4' } { Show-Cloud }
                { $_ -in '05','5' } {
                    Invoke-Gallery @('queue', 'retry', '--summary', '--transfer-seconds', '21600')
                }
                { $_ -in '06','6' } {
                    $localAction = (Read-Host '1 本地预处理 / 2 发布已核验任务或续传 / 回车返回').Trim()
                    if ($localAction -eq '1') { Invoke-LocalSelection }
                    elseif ($localAction -eq '2') { Publish-LocalSelection }
                }
                { $_ -in '07','7' } { Show-Cloud $false }
                { $_ -in '08','8' } { Show-Cleanup }
                '10' { Show-Diagnostics }
                { $_ -in '09','9' } { Invoke-Item -LiteralPath (Join-Path $GalleryRoot 'docs/OPERATIONS.md') }
                { $_ -in '00','0' } {}
                default { Write-Host '请选择 01–10 或 00。' }
            }
        } catch { Write-Host $_.Exception.Message -ForegroundColor Yellow }
    } while ($selection -notin @('00','0'))
} finally { Pop-Location }
