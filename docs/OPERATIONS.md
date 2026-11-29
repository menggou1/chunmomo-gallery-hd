# 人工操作手册（初始化版）

当前尚无导入命令和自动处理工作流。以下是开发环境初始化及合成样本验收的操作说明，不代表正式资源流水线已上线。

## 一、准备工具

安装 Git、GitHub CLI、Python 和 Node.js（具体版本待程序基线确定）。打开 PowerShell，执行 git --version、gh --version、python --version、node --version 确认工具存在。

## 二、克隆仓库

```powershell
git clone https://github.com/menggou1/chunmomo-gallery-hd.git
cd chunmomo-gallery-hd
git status
gh auth status
```

如未登录，执行 gh auth login，按提示选择 GitHub.com 和浏览器登录。不要分享认证令牌。

## 三、日常状态检查

- 打开仓库 Code 页面确认当前分支和最新提交。
- 打开 Actions 查看测试结果；绿色代表通过，红色代表失败，黄色代表运行中。当前未配置工作流时显示空列表是正常的。
- 在 PowerShell 执行 Get-PSDrive -PSProvider FileSystem 查看磁盘剩余空间。
- 合成测试文件可用 Get-FileHash -Algorithm SHA256 -LiteralPath '测试文件路径' 计算哈希。
- 不要将压缩包、个人文件、密码或令牌加入 Git。

## 四、故障与恢复

命令失败时先保留完整错误输出，不重复启动相同任务。网络故障按平台提示等待，不更换账户规避限制。磁盘不足时停止处理，不删除未经验证的源文件。任何真实资源发布前先确认相应授权及可恢复的独立备份。

## 五、后续必须补齐的人工手册

处理器开发完成后，补充针对授权样本的完整单批操作、磁盘预算、状态查询、远端完整性核验、失败恢复与安全清理命令。每条命令应提供实际示例、预期输出和错误处理。不得要求维护者每次常规操作都求助 AI。
