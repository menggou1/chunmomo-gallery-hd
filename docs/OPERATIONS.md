# 人工操作手册

[返回项目首页](../README.md) · [开发进度](../PLAN.md) · [架构设计](../ARCHITECTURE.md)

## 先看这里：我现在要做什么？

| 当前情况 | 阅读位置 |
| --- | --- |
| 第一次使用 / 换电脑 | [01 环境初始化](#op-01) |
| 在本机验证合成或明确授权样本 | [02 本地处理](#op-02) → [03 本地预览](#op-03) |
| 检查程序是否正常 | [04 合成测试](#op-04) |
| 查询发布模块的既有接口 | [05 发布接口参考](#op-05) |
| 查询云端模块的既有接口 | [06 云端接口参考](#op-06) |
| 检查网页部署状态 | [07 部署及恢复](#op-07) |

## 操作目录

- [01 环境初始化](#op-01)
- [02 本地处理](#op-02)
- [03 本地预览](#op-03)
- [04 合成测试](#op-04)
- [05 发布接口参考](#op-05)
- [06 云端接口参考](#op-06)
- [07 部署及恢复](#op-07)

## 使用边界与当前状态

本手册的开发验证使用合成或明确授权的样本。资源权利与发布范围由维护者核实。当前尚无自动暂存 Release 扫描、批量任务调度或自动清理功能；不要将这些计划功能视为可用命令。每次新开 PowerShell 时应确认仓库目录和解释器路径。已有发布与云端接口说明为代码参考，不代表真实资源联调已经通过。

以下程序和工作流已实现。实际 Release 发布、Pages 上线和资源清理由仓库维护者操作。图片来源、授权及对外发布由维护者负责。

<a id="op-01"></a>

## 01 环境初始化：准备 Windows 工具

[返回操作目录](#操作目录)

在本仓库根目录打开 PowerShell。需要 Python 3.11、Git、GitHub CLI。Node.js 用于检查前端语法。

```powershell
git status
if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
    $env:Path = "${env:ProgramFiles}\GitHub CLI;$env:Path"
}
gh auth status
py -3.11 -m venv .gallery/venv
$python = '.gallery/venv/Scripts/python.exe'
$env:PYTHONUTF8 = '1'
& $python -m pip install -r requirements.txt
& $python -m pip check
& $python -m gallery_hd --help
```

预期依赖检查显示 `No broken requirements found.`，帮助列出 `prepare`、`status`、`verify`、`publish`、`check-index`、`build`、`fetch`。如果找不到 `gh`，用 `& 'C:\Program Files\GitHub CLI\gh.exe' auth status` 检查默认安装位置。需要登录时执行 `gh auth login`。检查失败时先确认 Python 版本及解释器路径，再重新安装依赖。

<a id="op-02"></a>

## 02 本地处理：导入单册并校验本地附件

[返回操作目录](#操作目录)

前置：[01 环境初始化](#op-01)。仅使用合成或明确授权的样本；以下路径为示例，需要替换为自己的测试路径。

```powershell
$sample = 'D:\gallery-input\sample'
$work = 'work/local'
& $python -m gallery_hd --work $work prepare "$sample\002.gz" --batch 002 --title '样本 002' --source-label authorized --password-file "$sample\解压码.txt"
& $python -m gallery_hd --work $work status --batch 002
& $python -m gallery_hd --work $work verify --batch 002
```

首次成功时 `prepare` 返回 `"phase": "processing"`、`"prepared": true` 和图片数。`status` 显示阶段、时间和最近失败。`verify` 重新读取每个文件，返回 `"verified": "local"`、图片数及去重后的附件数。回执和附件保存在 `work/local/002/prepared/`。

同一册可使用已解包的源目录，或者直接指定 `.7z.001`。为分别核验三条路径，选用不同工作目录。

```powershell
& $python -m gallery_hd --work work/from-parts prepare "$sample\002\002.7z.001" --batch 002 --title '样本 002' --source-label authorized --password-file "$sample\解压码.txt"
& $python -m gallery_hd --work work/from-files prepare "$sample\002" --batch 002 --title '样本 002' --source-label authorized
```

- 密码文件为单行 UTF-8 或带 BOM 的 UTF-16。省略 `--password-file` 时，程序读取进程的 `GALLERY_PASSWORD`。请由安全环境提供真实密码。
- 默认最多解三层，累计写入 4 GiB，保留磁盘余量 512 MiB。用 `Get-PSDrive -PSProvider FileSystem` 查看空间。确认空间后可在子命令前添加 `--max-write-gib 8 --max-seconds 1800`。解包、下载和构建各自计算预算。
- 密码错误或分卷缺失时，核对原密码文件和同目录内连续编号后原样重试。输入存在图片及同册压缩包时，目录导入使用图片树。目录仅含压缩包时，需有一个可识别的入口。
- 如果系统中断留下 `.lock`，先从状态和锁文件核对机器名、PID，并确认对应进程已退出。可在同一仓库内把该锁重命名归档，例如 `Rename-Item -LiteralPath 'work/local/002/.lock' -NewName '.lock.interrupted'`。预期原锁位置解除占用。进程仍在时继续等待。已存在 `prepared` 时先执行 `verify`，需要重做时使用新工作目录。

<a id="op-03"></a>

## 03 本地预览：构建和预览

[返回操作目录](#操作目录)

前置：[02 本地处理](#op-02) 中本地 verify 成功。失败先返回该节检查回执。

```powershell
& $python -m gallery_hd --work $work build --batch 002 --output dist/local-002
& $python -m gallery_hd check-index
& $python -m gallery_hd build --output dist/public
& $python -m http.server 8000 --bind 127.0.0.1 --directory dist/local-002
```

本地构建输出 `"mode": "local"` 且复制所选批次附件。公开构建输出 `"mode": "public"`，使用公开索引。打开 [本机预览](http://127.0.0.1:8000/) 后可点击图片，再点击「加载原图」。结束预览按 Ctrl+C。输出目录已存在时换一个路径。浏览器读失败时检查索引验证结果及预览服务的目录和端口。

<a id="op-04"></a>

## 04 合成测试：合成验收

[返回操作目录](#操作目录)

前置：[01 环境初始化](#op-01)。可独立执行，不需要真实资源。测试通过后可查看 [07 部署及恢复](#op-07)。

```powershell
& $python -m unittest discover -v
node --check site/gallery.js
& $python -m tests.fixtures --output work/synthetic-input
$env:GALLERY_PASSWORD = 'synthetic-fixture-only'
try {
    & $python -m gallery_hd --work work/browser prepare work/synthetic-input/outer.gz --batch synthetic --title 'Synthetic' --source-label synthetic
} finally {
    Remove-Item Env:GALLERY_PASSWORD
}
& $python -m gallery_hd --work work/browser build --batch synthetic --output dist/browser/synthetic
& $python -m gallery_hd build --output dist/browser/empty
& $python -m pip install playwright==1.61.0
& $python -m playwright install chromium
& $python -m tests.browser_smoke --site-root dist/browser
```

单元测试成功显示 `OK`，Windows 可能跳过符号链接测试。合成夹具应生成 3 张图片，浏览器验收显示 `Browser checks passed`。重复执行时给夹具、工作目录和构建产物选用新路径。浏览器下载失败时可以用 `--browser-executable` 指定已安装的 Chromium 兼容程序。浏览器测试的空图库应使用仓库初始空索引或一个独立空索引。

默认分支的 `verify.yml` 在推送及 PR 上执行合成验收。手动运行时会额外使用 `ARCHIVE_PASSWORD` 加密并解开合成样本，可在 Actions 页面查看 `secret-fixture`。也可执行以下命令。

```powershell
gh workflow run verify.yml --ref main
gh run list --workflow verify.yml --limit 5
$runId = Read-Host '输入上一步中本次手动运行的 ID'
gh run watch $runId --exit-status
```

预期 Windows 和 Linux 测试成功，手动运行还应出现 `secret-fixture`。工作流找不到时确认代码已进入默认分支。合成密码测试失败时核对仓库 Secret 名和运行分支。历史运行失败时在 Actions 中查看失败步骤后重新运行。

<a id="op-05"></a>

## 05 发布接口参考：发布到本仓库 Release

[返回操作目录](#操作目录)

此节保留现有接口文档，仅用于具备发布许可的资源或合成样本；尚未验证真实远程联调。

维护者先在本仓库选择已发布、允许追加附件的 Release。单个附件须小于 2 GiB。公开附件带有可直接访问的 URL。

```powershell
gh release list --repo menggou1/chunmomo-gallery-hd
& $python -m gallery_hd --work $work --max-seconds 1800 publish --batch 002 --release gallery-002
& $python -m gallery_hd check-index --remote
git diff -- catalog/index.json
```

成功时 `publish` 返回 `"phase": "indexed"`，并列出索引相册数。`check-index --remote` 返回 `verifiedAssets`，对每个索引附件检查远端状态、字节数、SHA-256 和下载地址。维护者审阅索引差异后提交 `catalog/index.json`。 [GitHub Release 附件 API](https://docs.github.com/en/rest/releases/assets)

上传中断时保留源及回执。按错误中的限流等待时间或网络恢复情况，用同一批次、工作目录和 Release 再执行 `publish`。符合回执的已有附件会被复用。若报告远端同名附件不符，联系维护者核对附件和回执，由维护者决定恢复方案。索引写入失败时检查输出路径权限和锁，再用同一参数重试。

<a id="op-06"></a>

## 06 云端接口参考：云端处理单册

[返回操作目录](#操作目录)

此节为现有单册工作流参考，并非自动批量任务队列。使用合成或明确授权样本验证。

`ingest.yml` 从 `gallery-publish` 环境或仓库的 `GALLERY_SOURCE_URL` Secret 读取限时 HTTPS 下载地址，从仓库 Secret `ARCHIVE_PASSWORD` 读取解包密码。输入可为含内层分卷的单个外包。用本地 `Get-FileHash` 取得该包 SHA-256。维护者在 Actions 页面选择 **Process and publish one album**，填写批次、标题、来源标记、SHA-256 和已存在的 Release 标签。此运行会上传公开附件。

独立下载入口也可在 PowerShell 使用。先由安全环境设置 `GALLERY_SOURCE_URL`。

```powershell
$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath "$sample\002.gz").Hash
& $python -m gallery_hd fetch --sha256 $hash --output work/cloud-input/source.7z
```

下载成功返回 `"downloaded": true` 及 SHA-256。校验失败时确认地址对应的原始文件、限时签名和哈希。目标路径已存在时使用新路径。处理成功后下载 Actions 的 `verified-catalog` 产物，核对运行使用的提交和本地最新索引，审阅后由维护者提交。若该运行基于旧索引，可以在最新 `main` 上以同一 Release 重新运行，已匹配附件会被复用。

<a id="op-07"></a>

## 07 部署及恢复：Pages 部署与恢复

[返回操作目录](#操作目录)

前置：[04 合成测试](#op-04) 通过，并确认公开索引仅引用获准发布的资源。当前空索引部署已经通过，真实资源部署未验收。

在本仓库的 **Settings → Pages** 将 Source 设为 **GitHub Actions**。维护者确认 `main` 的索引和代码后，手动运行 **Deploy HD gallery to Pages**。

```powershell
gh workflow run pages.yml --ref main
gh run list --workflow pages.yml --limit 5
$runId = Read-Host '输入上一步中本次手动运行的 ID'
gh run watch $runId --exit-status
```

预期构建先远端核验索引，再部署静态站点。打开 Actions 报告中的 `page_url` 核对相册、缩略图和按需原图。Pages 未启用时检查仓库设置。索引或附件核验失败时恢复可用索引版本或重新核验对应 Release，提交修复后再运行。

清理当前由维护者执行。先验证公开索引和远端附件，再在独立存储验证可恢复的源文件和对应 SHA-256。保持已发布的附件及历史版本可用。自动清理及 `cleaned` 状态转换尚未启用。
