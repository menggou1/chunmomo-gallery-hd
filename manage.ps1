param(
    [ValidateSet('Menu', 'Check', 'Status', 'Install')]
    [string] $Action = 'Menu'
)
$ErrorActionPreference = 'Stop'
$GalleryRoot = $PSScriptRoot
$VenvPython = Join-Path $GalleryRoot '.gallery/venv/Scripts/python.exe'
$env:PYTHONUTF8 = '1'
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
    & $VenvPython -m gallery_hd @Arguments
    if ($LASTEXITCODE -ne 0) { throw '操作未完成，任务及原始文件均保留，请按提示恢复。' }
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
    Invoke-Gallery (@('--max-seconds', '3600', 'queue', 'add') + $files)
    Invoke-Gallery @('--max-seconds', '3600', 'queue', 'upload')
    Write-Host 'queued 且存在 remoteVerifiedAt 表示源包核验及队列登记成功。失败项请保留原件。'
}
function Show-Queue {
    & $VenvPython -m gallery_hd queue cloud-status *> $null
    if ($LASTEXITCODE -ne 0) { Write-Host '云端暂不可用，以下显示本地保留进度。' }
    $raw = & $VenvPython -m gallery_hd queue status
    if ($LASTEXITCODE -ne 0) { throw '无法读取本地队列。' }
    $queue = $raw | ConvertFrom-Json
    $states = @{
        registered='待上传'; uploading='上传中'; staged='远端核验通过'; queued='等待云端'
        processing='正在处理'; prepared='本地核验通过'; failed='失败，可重试'; blocked='权限阻断'
        completed_private='非公开处理完成'; pending_index='等待索引合并'; done='索引已提交'
        oversize='超大包待本地处理'; multipart='原始分卷待本地处理'; paused='已暂停'
    }
    $queue.tasks | Select-Object @{n='相册';e={$_.album}},@{n='来源';e={$_.label}},
        @{n='状态';e={if($states.ContainsKey($_.status)){$states[$_.status]}else{$_.status}}},
        @{n='上传';e={if($_.progress){'{0:N1}%' -f (100*$_.progress.bytes/$_.progress.total)}}},
        @{n='照片';e={$_.photos}},@{n='失败原因';e={$_.failure}} | Format-Table -Wrap
    if ($queue.rejected) { $queue.rejected | Select-Object @{n='未登记文件';e={$_.source}},@{n='拒绝原因';e={$_.reason}} | Format-Table -Wrap }
    if ($queue.metadata.dispatch.status -eq 'failed') { Write-Host ('最近云端触发未完成，原包与队列保留：' + $queue.metadata.dispatch.reason) }
}
function Show-Cloud {
    $raw = & $VenvPython -m gallery_hd queue cloud-status
    if ($LASTEXITCODE -ne 0) { throw '云端队列不可用；本地任务仍保留。' }
    $state = $raw | ConvertFrom-Json
    $state.jobs.PSObject.Properties.Value | Select-Object album,label,status,attempts,failure | Format-Table -Wrap
    $state.deployments | ConvertTo-Json -Depth 8
    $state.repositoryState | ConvertTo-Json -Depth 8
    $choice = (Read-Host '云端任务操作：P 暂停 / R 恢复 / 回车返回').Trim().ToUpperInvariant()
    if ($choice -in @('P','R')) {
        $jobs = @($state.jobs.PSObject.Properties.Value)
        for ($i = 0; $i -lt $jobs.Count; $i++) { Write-Host ("{0}. 相册 {1}：{2}" -f ($i+1), $jobs[$i].album, $jobs[$i].status) }
        $number = 0
        if (-not [int]::TryParse((Read-Host '选择列表序号'), [ref]$number) -or $number -lt 1 -or $number -gt $jobs.Count) { return }
        $operation = 'pause'
        if ($choice -eq 'R') { $operation = 'resume' }
        Invoke-Gallery @('queue', $operation, '--job', $jobs[$number-1].id)
    }
}
function Show-Cleanup {
    Invoke-Gallery @('queue', 'disk')
    Show-Queue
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
    if ($Action -eq 'Status') { Show-Queue; return }
    do {
        Write-Host @'

Chunmomo Gallery HD
01 上传源压缩包
02 批量上传
03 查看全部任务进度
04 云端队列管理
05 重试失败任务
06 超大压缩包处理
07 索引与部署状态
08 磁盘空间及安全清理
09 操作手册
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
                    Invoke-Gallery @('queue', 'retry')
                    Invoke-Gallery @('--max-seconds', '3600', 'queue', 'upload')
                }
                { $_ -in '06','6' } {
                    Invoke-Gallery @('queue', 'disk')
                    Write-Host '超大原包不拆分、不改包。可在本机按原包处理，或等待配置合规存储。'
                    $password = (Read-Host '本地处理请输入密码文件完整路径，回车返回').Trim('"')
                    if ($password) { Invoke-Gallery @('--max-write-gib','16','--max-seconds','3600','queue','local','--password-file',$password) }
                }
                { $_ -in '07','7' } { Invoke-Gallery @('permission-audit'); Show-Cloud }
                { $_ -in '08','8' } { Show-Cleanup }
                { $_ -in '09','9' } { Invoke-Item -LiteralPath (Join-Path $GalleryRoot 'docs/OPERATIONS.md') }
                { $_ -in '00','0' } {}
                default { Write-Host '请选择 01–09 或 00。' }
            }
        } catch { Write-Host $_.Exception.Message -ForegroundColor Yellow }
    } while ($selection -notin @('00','0'))
} finally { Pop-Location }
