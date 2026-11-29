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

## 数据原则

密码由本地密码文件或环境变量提供，Actions 把 `ARCHIVE_PASSWORD` 映射到进程的 `GALLERY_PASSWORD`。公开索引只包含相册和附件元数据。常规 CI 使用合成数据。维护者指定的测试素材可以在本机只读处理。

云端任务以 HTTPS 下载单个外层包，校验维护者提供的 SHA-256 后调用同一个本地处理入口。运行结果中的候选索引可交由维护者审阅。Pages 仅部署 `main` 上的索引和静态文件，并在打包前再次核验索引涉及的 Release 附件。

## 容量

GitHub 单附件必须小于 2 GiB。处理器在每层解包前检查成员声明总量，并在写入时扣减预算和检查剩余空间。嵌套层写入和发布附件都计入处理预算。工具默认保留 512 MiB 磁盘余量，提供协作式超时，Actions 另有 job 硬超时。 [GitHub Release 附件限制](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)
