# 系统架构

## 边界

新仓库独立管理程序、索引、测试和部署；旧仓库只作为代码参考，不写入旧仓库。

## 组件

- `site/` 是独立静态前端。列表请求缩略图，打开查看器时请求预览，点击「加载原图」时才请求原件。
- `catalog/index.schema.json` 定义 v1 索引。相册按 ID、图片按规范化相对路径自然排序。图片 ID 由规范化路径及原图 SHA-256 派生，排序位置可随增补变化。
- `gallery_hd/archives.py` 检查签名、连续分卷编号、7z 总长度、首尾头 CRC 和成员路径。分卷按实际长度拼成只读虚拟流。使用 7zAES 密码解出嵌套层，逐条校验声明容量与实际写入。输入有图片时使用图片树；无图片时要求单个候选压缩包。
- `gallery_hd/processor.py` 逐张处理静态 JPEG、PNG 和 WebP，保存字节一致的原件，生成长边上限 360 px 和 1800 px 的 WebP。索引原图尺寸按 EXIF 显示方向记录。附件名由 SHA-256 和真实格式组成。
- `gallery_hd/release.py` 串行上传，按限流响应等待或返回可重试失败。远端记录中的状态、大小、SHA-256 和 URL 全部匹配后，才在索引锁下原子替换索引。跨设备同时操作时，采用同一 Release 检查和续传。
- 批次状态使用 `pending`、`staged`、`processing`、`uploaded`、`verified`、`indexed`。`processing` 配合 `prepared: true` 表示本地回执已生成，`failure` 记录异常。`cleaned` 保留给清理操作。
- `manage.ps1` 从脚本所在仓库启动，检测本地环境和磁盘，通过现有 CLI 完成处理、核验和预览，调用 GitHub CLI 查询或手动提交远程任务。公开操作在菜单中要求明确确认。
- `index-release` 使用本地回执和已有远端附件生成索引。`apply-index` 从云端候选取指定相册，核验该相册的远端附件后合并至当前索引。二者沿用同一个原子索引写入入口。

## 数据原则

密码由本地密码文件或环境变量提供，Actions 把 `ARCHIVE_PASSWORD` 映射到进程的 `GALLERY_PASSWORD`。公开索引只包含相册和附件元数据。常规 CI 测试契约和构建，无需图片附件。完整资源回归在明确配置 002 的本机运行。

云端任务以 HTTPS 下载单个包，校验维护者提供的 SHA-256 后调用同一个处理入口。下载来源可用私有 Secret 或明确公开的同仓库 Release 暂存包。默认仅生成和核验临时文件。明确选择公开发布时，任务将附件追加到现有 Release，并为该单册生成候选索引。维护者检查候选，再由本地工具合并。Pages 仅部署 `main` 上的索引和静态文件，并在打包前再次核验索引涉及的 Release 附件。

应用记录当前批次与 Actions 运行状态。自动批量队列、暂存扫描及自动清理尚未实现，原始资料、远端附件及历史版本的保留由维护者管理。

## 容量

GitHub 单附件必须小于 2 GiB。处理器在每层解包前检查成员声明总量，并在写入时扣减预算和检查剩余空间。嵌套层写入和发布附件都计入处理预算。工具默认保留 512 MiB 磁盘余量，提供协作式超时，Actions 另有 job 硬超时。 [GitHub Release 附件限制](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)
