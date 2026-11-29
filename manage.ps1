param(
    [ValidateSet('Menu', 'Check', 'Status')]
    [string] $Action = 'Menu'
)

$ErrorActionPreference = 'Stop'
$GalleryRoot = $PSScriptRoot
$GalleryRepository = 'menggou1/chunmomo-gallery-hd'
$Work = Join-Path $GalleryRoot 'work'
$VenvPython = Join-Path $GalleryRoot '.gallery/venv/Scripts/python.exe'
$Index = Join-Path $GalleryRoot 'catalog/index.json'
$env:PYTHONUTF8 = '1'
if ([Console]::IsInputRedirected) {
    [Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
}

function Find-Executable([string] $Name, [string] $Fallback = '') {
    $command = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command) { return $command.Source }
    if ($Fallback -and (Test-Path -LiteralPath $Fallback -PathType Leaf)) { return $Fallback }
}

function Invoke-Checked([string] $Executable, [string[]] $Arguments) {
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "命令退出码为 $LASTEXITCODE。请查看上面的错误。" }
}

function Get-Python311 {
    $launcher = Find-Executable 'py.exe'
    if ($launcher) {
        $path = & $launcher '-3.11' '-c' 'import sys; print(sys.executable)' 2>$null
        if ($LASTEXITCODE -eq 0) { return $path }
    }
    $python = Find-Executable 'python.exe'
    if ($python) {
        $version = & $python '-c' 'import sys; print(str(sys.version_info.major)+chr(46)+str(sys.version_info.minor))' 2>$null
        if ($LASTEXITCODE -eq 0 -and $version -eq '3.11') { return $python }
    }
}

function Get-Gh {
    Find-Executable 'gh.exe' (Join-Path $env:ProgramFiles 'GitHub CLI/gh.exe')
}

function Invoke-GitHub([string[]] $Arguments) {
    $gh = Get-Gh
    if (-not $gh) { throw '未找到 GitHub CLI。请按手册第 01 节安装。' }
    & $gh auth status --hostname github.com *> $null
    if ($LASTEXITCODE -ne 0) { throw 'GitHub CLI 尚未登录。请在 PowerShell 执行 gh auth login。' }
    Invoke-Checked $gh ($Arguments + @('--repo', $GalleryRepository))
}

function Show-Environment {
    Write-Host "仓库目录  $GalleryRoot"
    $available = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($GalleryRoot)).AvailableFreeSpace
    Write-Host ('磁盘余量  {0:N2} GiB（默认每批写入上限 4 GiB，额外保留 512 MiB）' -f ($available / 1GB))
    if ($available -lt 4.5GB) { Write-Host '当前余量低于默认预算与保留空间之和。导入前请检查本批所需容量。' }
    $python = Get-Python311
    if ($python) { Write-Host "Python 3.11  $python" } else { Write-Host 'Python 3.11  未找到；见第 01 节。' }
    if (Test-Path -LiteralPath $VenvPython -PathType Leaf) {
        & $VenvPython -c 'import PIL, py7zr, jsonschema' *> $null
        if ($LASTEXITCODE -eq 0) { Write-Host '项目依赖  可用' } else { Write-Host '项目依赖  不全；选择 2 修复。' }
    } else { Write-Host '项目环境  未初始化；选择 2。' }
    $gh = Get-Gh
    if ($gh) {
        & $gh auth status --hostname github.com *> $null
        if ($LASTEXITCODE -eq 0) { Write-Host 'GitHub CLI  已登录' } else { Write-Host 'GitHub CLI  未登录；见第 01 节。' }
    } else { Write-Host 'GitHub CLI  未安装。' }
    $git = Find-Executable 'git.exe'
    if ($git) { Invoke-Checked $git @('status', '--short', '--branch') }
}

function Initialize-Environment {
    if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
        $python = Get-Python311
        if (-not $python) { throw '请先安装 Python 3.11，再选择 2。' }
        Invoke-Checked $python @('-m', 'venv', '.gallery/venv')
    }
    Invoke-Checked $VenvPython @('-m', 'pip', 'install', '-r', 'requirements.txt')
    Invoke-Checked $VenvPython @('-m', 'pip', 'check')
}

function Invoke-Gallery([string[]] $Arguments) {
    if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) { throw '请先选择 2，初始化项目环境。' }
    Invoke-Checked $VenvPython (@('-m', 'gallery_hd') + $Arguments)
}

function Read-Required([string] $Prompt) {
    $value = (Read-Host $Prompt).Trim()
    if (-not $value) { throw '本次操作已取消。' }
    return $value
}

function Read-ChoiceField([string] $Prompt, [string] $Default) {
    $value = (Read-Host "$Prompt [$Default]").Trim()
    if ($value) { return $value }
    return $Default
}

function Read-SourceLabel {
    $label = Read-ChoiceField '来源标识' 'third_party_leakage'
    if ($label -notin @('third_party_leakage', 'authorized')) { throw '请选择 third_party_leakage 或 authorized。' }
    return $label
}

function Import-Album {
    $source = (Read-Required '输入源目录、外层包或首卷的完整路径').Trim('"')
    $batch = Read-Required '输入批次 ID，例如 002'
    Write-Host '相册名称将从图片最内层文件夹自动解析。'
    $label = Read-SourceLabel
    $limit = Read-ChoiceField '累计写入上限（GiB）' '4'
    $parent = Split-Path -Path $source -Parent
    $defaultPassword = if ($parent) { Join-Path $parent '解压码.txt' }
    $passwordPrompt = '加密资料的密码文件路径，无密码直接回车'
    if ($defaultPassword -and (Test-Path -LiteralPath $defaultPassword -PathType Leaf)) {
        $passwordPath = Read-ChoiceField '密码文件路径，回车使用找到的文件' $defaultPassword
    } else {
        $passwordPath = Read-Host $passwordPrompt
    }
    $passwordPath = $passwordPath.Trim().Trim('"')
    $arguments = @('--max-write-gib', $limit, 'prepare', $source, '--batch', $batch, '--source-label', $label)
    if ($passwordPath) { $arguments += @('--password-file', $passwordPath) }
    Invoke-Gallery $arguments
    Invoke-Gallery @('verify', '--batch', $batch)
    Write-Host '本地附件已核验。选 7 可以生成公开索引，选 9 可以先本地预览。'
}

function Show-Batches {
    if (-not (Test-Path -LiteralPath $Work -PathType Container)) { Write-Host '没有本地批次。选择 3 开始导入。'; return }
    $batches = @(Get-ChildItem -LiteralPath $Work -Directory | Where-Object {
        Test-Path -LiteralPath (Join-Path $_.FullName 'state.json') -PathType Leaf
    })
    if (-not $batches) { Write-Host '默认 work 目录尚无批次回执。用 --work 指定的其他目录请通过 CLI 查看。'; return }
    $labels = @{pending='等待处理'; staged='输入已确认'; processing='已进入本地处理'; uploaded='附件已上传'; verified='远端附件已核验'; indexed='索引已写入'; cleaned='产物已清理'}
    foreach ($entry in $batches) {
        try {
            $state = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $entry.FullName 'state.json') | ConvertFrom-Json
            $phase = $labels[[string]$state.phase]
            if ($state.prepared -and $state.phase -eq 'processing') { $phase = '本地回执已生成' }
            if (-not $phase) { $phase = $state.phase }
            Write-Host "$($entry.Name)  $phase"
            if ($state.release) { Write-Host "  Release $($state.release)" }
            if ($state.failure) { Write-Host "  失败  $($state.failure)。恢复方法见第 10 节。" }
            if (Test-Path -LiteralPath (Join-Path $entry.FullName '.lock')) { Write-Host '  有任务锁，核实进程后再重试。' }
        } catch { Write-Host "$($entry.Name)  状态文件无法读取。请参阅第 10 节。" }
    }
}

function Manage-Releases {
    Invoke-GitHub @('release', 'list', '--limit', '20')
    Write-Host '列表为空表示尚无 Release。输入目标 Tag 可查看已有附件。'
    $tag = (Read-Host '输入 Tag 查看，或输入 + 创建公开的测试预发行版，直接回车返回').Trim()
    if (-not $tag) { return }
    if ($tag -ne '+') {
        Invoke-GitHub @('release', 'view', $tag, '--json', 'tagName,isDraft,isPrerelease,assets,url')
        return
    }
    $tag = Read-Required '新测试 Tag，例如 album-002-hd-v1'
    if ($tag -notmatch '\Aalbum-[a-z0-9][a-z0-9_-]{0,63}-hd-v[1-9][0-9]*\z') { throw 'Tag 须为 album-相册ID-hd-v版本，例如 album-002-hd-v1。' }
    if ((Read-Host "将在公开仓库创建测试 Release 和 Tag。输入 PUBLIC $tag 确认") -cne "PUBLIC $tag") { return }
    Invoke-GitHub @('release', 'create', $tag, '--target', 'main', '--prerelease', '--latest=false', '--title', "图库联调 $tag", '--notes', '图库开发验收。发布范围由仓库维护者确认。')
}

function Manage-Index {
    $mode = Read-Required '输入 1 上传并生成索引，2 用现有远端附件重建，3 导入云端候选'
    if ($mode -notin @('1', '2', '3')) { throw '请选择 1、2 或 3。' }
    $batch = Read-Required '输入批次 ID'
    if ($mode -eq '3') {
        $candidate = (Read-Required '输入解压后的候选 index.json 完整路径').Trim('"')
        Invoke-Gallery @('apply-index', '--candidate', $candidate, '--album', $batch)
    } else {
        $tag = Read-Required '输入已经发布的 Release Tag'
        $command = 'index-release'
        if ($mode -eq '1') {
            if ((Read-Host "附件将公开。输入 PUBLIC $batch 确认批次") -cne "PUBLIC $batch") { return }
            $command = 'publish'
        }
        Invoke-Gallery @('--max-seconds', '1800', $command, '--batch', $batch, '--release', $tag)
    }
    Write-Host "索引文件  $Index"
    Write-Host '选 8 核验，选 9 预览。需要上线时按第 08 节提交并推送。'
}

function Preview-Gallery {
    $batch = (Read-Host '输入批次 ID 预览本地附件，直接回车预览正式索引').Trim()
    $output = Join-Path 'dist' ("preview-" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
    $arguments = @('build', '--output', $output)
    if ($batch) { $arguments += @('--batch', $batch) }
    Invoke-Gallery $arguments
    $port = Read-ChoiceField '本机预览端口' '8000'
    Write-Host "在浏览器打开 http://127.0.0.1:$port/ ，按 Ctrl+C 结束服务。"
    Invoke-Checked $VenvPython @('-m', 'http.server', $port, '--bind', '127.0.0.1', '--directory', $output)
}

function Show-Runs {
    Invoke-GitHub @('run', 'list', '--limit', '15')
    $id = (Read-Host '输入 Run ID 看步骤详情，直接回车返回').Trim()
    if ($id) {
        if ($id -notmatch '\A[0-9]+\z') { throw 'Run ID 必须是数字。' }
        Invoke-GitHub @('run', 'view', $id)
    }
}

function Start-Cloud {
    $batch = Read-Required '批次 ID'
    Write-Host '相册名称将从图片最内层文件夹自动解析。'
    $label = Read-SourceLabel
    $hash = (Read-Required '源文件 SHA-256').ToLowerInvariant()
    if ($hash -notmatch '\A[0-9a-f]{64}\z') { throw 'SHA-256 必须是 64 位十六进制。' }
    $limit = Read-ChoiceField '每阶段累计写入上限（GiB）' '4'
    $fields = @('-f', "batch=$batch", '-f', "source_label=$label", '-f', "source_sha256=$hash", '-f', "max_write_gib=$limit")
    $asset = (Read-Host '无私有下载 Secret 时，可输入同仓库公开 Release 的暂存包文件名').Trim()
    $tag = (Read-Host '目标 Release Tag（公开发布必填，例如 album-002-hd-v1）').Trim()
    $sourceTag = ''
    if ($asset) {
        $sourceTag = Read-ChoiceField '暂存包所在源 Tag，回车沿用目标 Tag' $tag
        if (-not $sourceTag) { throw '公开暂存包需要源 Release Tag。' }
    }
    $publish = (Read-Host "直接回车仅处理。若已确认对外发布范围，输入 PUBLIC $batch").Trim()
    if ($publish -and $publish -cne "PUBLIC $batch") { throw '确认文本不匹配，未提交任务。' }
    if ($publish -and -not $tag) { throw '公开发布需要已有 Release 的 Tag。' }
    $fields += @('-f', "release_tag=$tag", '-f', "source_release_tag=$sourceTag", '-f', "source_asset=$asset", '-f', "publish_assets=$([bool]$publish)".ToLowerInvariant())
    Invoke-GitHub (@('workflow', 'run', 'ingest.yml', '--ref', 'main') + $fields)
    Write-Host '选 10 查询运行。发布成功时可下载 verified-catalog，再选 7 导入。'
}

function Deploy-Gallery {
    $git = Find-Executable 'git.exe'
    if (-not $git) { throw '请先安装 Git。' }
    Invoke-Checked $git @('fetch', 'origin', 'main')
    $head = Invoke-Checked $git @('rev-parse', 'HEAD')
    $remote = Invoke-Checked $git @('rev-parse', 'origin/main')
    $modified = Invoke-Checked $git @('status', '--porcelain', '--', 'catalog/index.json')
    if ($head -ne $remote -or $modified) { throw '本地 HEAD 或索引尚未与远程 main 对齐。请按第 08 节处理。' }
    Invoke-Gallery @('check-index', '--remote')
    if ((Read-Host '输入 DEPLOY 确认部署远程 main') -cne 'DEPLOY') { return }
    Invoke-GitHub @('workflow', 'run', 'pages.yml', '--ref', 'main')
    Invoke-GitHub @('run', 'list', '--workflow', 'pages.yml', '--limit', '5')
}

Push-Location -LiteralPath $GalleryRoot
try {
    if (-not (Test-Path -LiteralPath 'catalog/index.schema.json' -PathType Leaf)) {
        throw '无法识别图库仓库。请从完整检出的仓库运行 manage.ps1。'
    }
    if ($Action -eq 'Check') { Show-Environment; return }
    if ($Action -eq 'Status') { Show-Batches; return }
    Show-Environment
    do {
        Write-Host @'

Chunmomo Gallery HD
  1 环境检查       2 安装或修复项目环境   3 导入并核验单册
  4 本地批次进度   5 Release 管理         6 重新核验本地批次
  7 生成或恢复索引
  8 索引校验       9 本地网页预览         10 GitHub 任务及部署状态
 11 提交云端任务  12 启动 Pages 部署      0 退出
'@
        $selection = Read-Host '选择'
        try {
            switch ($selection) {
                '1' { Show-Environment }
                '2' { Initialize-Environment }
                '3' { Import-Album }
                '4' { Show-Batches }
                '5' { Manage-Releases }
                '6' { Invoke-Gallery @('verify', '--batch', (Read-Required '输入批次 ID')) }
                '7' { Manage-Index }
                '8' { Invoke-Gallery @('check-index', '--remote') }
                '9' { Preview-Gallery }
                '10' { Show-Runs }
                '11' { Start-Cloud }
                '12' { Deploy-Gallery }
                '0' {}
                default { Write-Host '请选择菜单中列出的编号。' }
            }
        } catch { Write-Host "操作未完成。$($_.Exception.Message)" -ForegroundColor Yellow }
    } while ($selection -ne '0')
} finally {
    Pop-Location
}
