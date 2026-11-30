param(
    [ValidateSet('Menu', 'Check', 'Status', 'Install')]
    [string] $Action = 'Menu'
)
$ErrorActionPreference = 'Stop'
$GalleryRoot = $PSScriptRoot
$VenvPython = Join-Path $GalleryRoot '.gallery/venv/Scripts/python.exe'
$env:PYTHONUTF8 = '1'
$OutputEncoding = [Text.UTF8Encoding]::new($false)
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
        $snapshot = (& $VenvPython -m gallery_hd queue status | ConvertFrom-Json)
        foreach ($task in $snapshot.tasks) { $before[$task.id] = ($task | ConvertTo-Json -Depth 30 -Compress) }
    }
    & $VenvPython -m gallery_hd @Arguments | ForEach-Object {
        $line = $_
        try { $result = $line | ConvertFrom-Json -ErrorAction Stop } catch { Write-Host $line; return }
        if ($result.PSObject.Properties.Name -contains 'retried') {
            Write-Host ("本次重试 {0} 个任务。" -f @($result.retried).Count)
            Show-TaskTable @($result.retried)
        } elseif ($result.tasks -and $null -ne $before) {
            $changed = @($result.tasks | Where-Object { $before[$_.id] -ne ($_ | ConvertTo-Json -Depth 30 -Compress) })
            Write-Host ("本次涉及 {0} 个本地任务。" -f $changed.Count)
            Show-TaskTable $changed
        } elseif ($result.PSObject.Properties.Name -contains 'tasks') { Write-Host '本次无任务变化。' }
        elseif ($result.PSObject.Properties.Name -contains 'failure') { Write-Host ("失败：{0}" -f $result.failure) }
        else {
            foreach ($prop in $result.PSObject.Properties) {
                if ($prop.Value -isnot [array] -and $prop.Value -isnot [System.Management.Automation.PSCustomObject]) { Write-Host ("{0}：{1}" -f $prop.Name, $prop.Value) }
            }
        }
    }
    if ($LASTEXITCODE -ne 0) { throw '操作未完成，任务及原始文件均保留，请按提示恢复。' }
}
function Invoke-GalleryJson([string[]] $Arguments, [string] $InputText) {
    if ($PSBoundParameters.ContainsKey('InputText')) {
        $raw = $InputText | & $VenvPython -m gallery_hd @Arguments
    } else {
        $raw = & $VenvPython -m gallery_hd @Arguments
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
function Read-PermissionBoolean([string] $Prompt) {
    while ($true) {
        $value = (Read-Host $Prompt).Trim()
        if ($value -in @('0','1')) { return $value }
        Write-Host '请输入 0（否）或 1（是）。' -ForegroundColor Yellow
    }
}
function Read-PermissionScope {
    while ($true) {
        $value = (Read-Host 'scope：0 无公开范围；1 original；2 preview；3 thumbnail；4 archive（可输入 123 或 1 2 3）').Trim()
        if ($value -notmatch '^(?:[0-4]+|[0-4](?:\s+[0-4])*)$') {
            Write-Host '请输入 0–4 的数字选项，可连续输入或用空格分隔。' -ForegroundColor Yellow
            continue
        }
        $digits = $value -replace '\s', ''
        if ($digits.Contains('0') -and $digits -match '[1-4]') {
            Write-Host '0 不得与其他许可范围同时使用。' -ForegroundColor Yellow
            continue
        }
        if ($digits -match '^0+$') { return '0' }
        $selected = @()
        foreach ($digit in @('1','2','3','4')) {
            if ($digits.Contains($digit)) { $selected += $digit }
        }
        return ($selected -join '')
    }
}
function Read-PermissionText([string] $Prompt, [bool] $Evidence = $false) {
    while ($true) {
        $value = Read-Host $Prompt
        if (-not [string]::IsNullOrWhiteSpace($value) -and ($Evidence -or $value -match '\p{L}')) { return $value.Trim() }
        Write-Host '请输入非空内容；核实人须包含文字。' -ForegroundColor Yellow
    }
}
function Save-Permission([string] $Album, [string] $Reference, [hashtable] $Values) {
    $arguments = @(
        'permission-save', '--album', $Album, '--reference-album', $Reference,
        '--input-stdin'
    )
    if ($Album -ne $Reference) { $arguments += '--confirm-identity' }
    $payload = @{
        processingAllowed = ($Values.processingAllowed -eq '1')
        privateUploadAllowed = ($Values.privateUploadAllowed -eq '1')
        redistributionVerified = ($Values.redistributionVerified -eq '1')
        maintainerApproved = ($Values.maintainerApproved -eq '1')
        scope = $Values.scope
        evidence = $Values.evidence
        reviewer = $Values.reviewer
    } | ConvertTo-Json -Compress
    while ($true) {
        try {
            $saved = Invoke-GalleryJson -Arguments $arguments -InputText $payload
            Write-Host ("相册 {0} 许可记录已校验、保存并同步。" -f $saved.album) -ForegroundColor Green
            return $true
        } catch {
            Write-Host ('保存或远端同步失败：' + $_.Exception.Message) -ForegroundColor Yellow
            while ($true) {
                $retry = (Read-Host '保留当前输入重试请输入 1；取消当前文件请输入 0').Trim()
                if ($retry -eq '1') { break }
                if ($retry -eq '0') { return $false }
                Write-Host '请输入 0 或 1。' -ForegroundColor Yellow
            }
        }
    }
}
function Ensure-Permission([string] $Album, [string] $Reference) {
    $status = Invoke-GalleryJson @('permission-get', '--album', $Album, '--reference-album', $Reference)
    if ($status.complete) {
        Write-Host ("相册 {0} 的许可记录完整，跳过填写。" -f $Album)
    } else {
        Write-Host ("相册 {0} 来源标识：{1}。请仅填写已核实的真实许可信息。" -f $Album, $status.label)
        :edit while ($true) {
            $values = @{}
            $values.processingAllowed = Read-PermissionBoolean 'processingAllowed：允许资源处理？0 否 / 1 是'
            $values.privateUploadAllowed = Read-PermissionBoolean 'privateUploadAllowed：允许非公开暂存？0 否 / 1 是'
            $values.redistributionVerified = Read-PermissionBoolean 'redistributionVerified：已核实公开再分发许可？0 否 / 1 是'
            $values.maintainerApproved = Read-PermissionBoolean 'maintainerApproved：已获维护者批准？0 否 / 1 是'
            $values.scope = Read-PermissionScope
            $values.evidence = Read-PermissionText 'evidence：手动填写实际许可依据' $true
            $values.reviewer = Read-PermissionText 'reviewer：手动填写核实人员'
            Write-Host ''
            Write-Host ("相册：{0}  来源标识：{1}" -f $Album, $status.label)
            Write-Host ("processingAllowed={0}  privateUploadAllowed={1}" -f $values.processingAllowed, $values.privateUploadAllowed)
            Write-Host ("redistributionVerified={0}  maintainerApproved={1}" -f $values.redistributionVerified, $values.maintainerApproved)
            Write-Host ("scope={0}  evidence={1}  reviewer={2}" -f $values.scope, $values.evidence, $values.reviewer)
            while ($true) {
                $confirmation = (Read-Host '输入 1 确认保存，0 取消当前文件，2 重新编辑').Trim()
                if ($confirmation -eq '1') {
                    if (-not (Save-Permission $Album $Reference $values)) { return $false }
                    break
                }
                if ($confirmation -eq '0') { return $false }
                if ($confirmation -eq '2') { continue edit }
                Write-Host '请输入 0、1 或 2。' -ForegroundColor Yellow
            }
            break
        }
    }
    try {
        Invoke-GalleryJson @('permission-check', '--album', $Album, '--operation', 'stage') | Out-Null
        return $true
    } catch {
        Write-Host ('许可记录已保留，但当前权限不允许继续暂存：' + $_.Exception.Message) -ForegroundColor Yellow
        return $false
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
    $ready = $false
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
                $identity = (Read-Host '请核实此文件的真实资源身份；确认不是为规避编号权限后输入 1，取消输入 0').Trim()
                if ($identity -ne '1') { Write-Host '已取消当前文件；继续处理下一文件。'; continue }
            }
            if (-not (Ensure-Permission $album $reference)) { continue }
            $arguments = @('--max-seconds', '3600', 'queue', 'add', $fullPath, '--album', $album)
            if ($album -ne $reference) { $arguments += '--confirm-identity' }
            $result = Invoke-GalleryJson $arguments
            $entry = $result.enqueued[0]
            if ($entry.rejected) {
                Write-Host ("当前文件未登记：{0}" -f $entry.rejected) -ForegroundColor Yellow
                continue
            }
            Write-Host ("相册 {0} 已加入本地上传队列。" -f $album) -ForegroundColor Green
            $ready = $true
        } catch {
            Write-Host ('当前文件未完成，原文件保留；继续下一文件：' + $_.Exception.Message) -ForegroundColor Yellow
        }
    }
    if ($ready) {
        Invoke-Gallery @('--max-seconds', '3600', 'queue', 'upload')
        Write-Host 'queued 且存在 remoteVerifiedAt 表示源包核验及队列登记成功。失败项请保留原件。'
    }
}
$TaskStates = @{
    registered='待上传'; uploading='上传中'; staged='远端核验通过'; queued='等待云端'
    processing='正在处理'; prepared='本地核验通过'; failed='失败'; blocked='权限阻断'
    completed_private='非公开处理完成'; pending_index='等待索引'; done='索引已提交'
    oversize='超大包'; multipart='原始分卷'; paused='已暂停'
}
function Show-TaskTable($Tasks) {
    @($Tasks) | Select-Object @{n='编号';e={$_.album}}, @{n='状态';e={if($TaskStates.ContainsKey($_.status)){$TaskStates[$_.status]}else{$_.status}}},
        @{n='照片';e={$_.photos}}, @{n='失败原因';e={$_.failure}} | Format-Table -Wrap | Out-Host
}
function Show-Queue([bool] $Browse = $true) {
    & $VenvPython -m gallery_hd queue cloud-status *> $null
    if ($LASTEXITCODE -ne 0) { Write-Host '云端暂不可用，以下显示本地保留进度。' }
    $queue = Invoke-GalleryJson @('queue', 'status')
    $tasks = @($queue.tasks)
    Write-Host ("任务总数：{0}" -f $tasks.Count)
    foreach ($group in ($tasks | Group-Object status | Sort-Object Name)) {
        $name = if ($TaskStates.ContainsKey($group.Name)) { $TaskStates[$group.Name] } else { $group.Name }
        Write-Host ("{0} ({1})：{2}" -f $name, $group.Name, $group.Count)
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
        $job = (Read-Host '输入完整任务 ID（可通过高级诊断查询）').Trim()
        if ($job) { $operation = if ($choice -eq 'P') { 'pause' } else { 'resume' }; Invoke-Gallery @('queue', $operation, '--job', $job) }
    }
}
function Show-Diagnostics {
    $choice = (Read-Host '完整 JSON：1 本地队列 / 2 云端与部署 / 回车返回').Trim()
    if ($choice -eq '1') { & $VenvPython -m gallery_hd queue status }
    elseif ($choice -eq '2') { & $VenvPython -m gallery_hd queue cloud-status }
    if ($choice -in @('1','2') -and $LASTEXITCODE -ne 0) { throw '诊断读取失败。' }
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
        Invoke-Gallery @('permission-audit')
        return
    }
    if ($Action -eq 'Status') { Show-Queue $false; return }
    do {
        Write-Host @'

Chunmomo Gallery HD
01 上传源压缩包
02 批量上传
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
                    Invoke-Gallery @('queue', 'retry', '--summary')
                    Invoke-Gallery @('--max-seconds', '3600', 'queue', 'upload')
                }
                { $_ -in '06','6' } {
                    Invoke-Gallery @('queue', 'disk')
                    Write-Host '超大原包不拆分、不改包。可在本机按原包处理，或等待配置合规存储。'
                    $password = (Read-Host '本地处理请输入密码文件完整路径，回车返回').Trim('"')
                    if ($password) { Invoke-Gallery @('--max-write-gib','16','--max-seconds','3600','queue','local','--password-file',$password) }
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
