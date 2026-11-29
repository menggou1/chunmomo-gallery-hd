# 前端来源

唯一界面基准：[menggou1/chunmomo-gallery](https://github.com/menggou1/chunmomo-gallery/tree/fae388cf00548cdc9e091e943cb34f2a6bda25a0)，固定提交 `fae388cf00548cdc9e091e943cb34f2a6bda25a0`，MIT 许可（许可全文见本仓库 LICENSE）。旧仓库保持只读。

- `site/style.css`：原样复制 `src/style.css`，不增改断点、样式或动画。
- `frontend/ui.ts`：原样复制 `src/ui.ts`，保留懒加载、解码、重试和状态处理。
- `frontend/main.ts`：复制 `src/main.ts`，只改 ESM 后缀、样式入口、HD 资源字段、源码/版权链接目标，并在查看器顶部增加一个版本选择框。选择框沿用原生控件和旧按钮高度，切换图片恢复预览。
- `frontend/storage.ts`：复制旧版存储逻辑，仅隔离 HD 键名及支持 HD 相册 ID。
- `frontend/data.ts`：替换数据契约适配，复用旧版排序/筛选函数。视图中的图片序号文件名继续按旧版 `001.webp` 格式显示，实际源文件名保留在 HD 索引与处理报告中；真实资源 URL 使用独立变体字段，避免原文件名差异改变悬停文字。
- `site/index.html`：复制旧版 HTML，仅替换脚本/样式引用以适配 Python 静态构建。
- `frontend/legacy-layout.ts`：固定旧提交真实相册索引中的帧尺寸元数据（不含图片）；只有相册图片数量一致时按原序号应用，以保留旧派生图尺寸舍入后的精确几何。实际图像尺寸和源文件元数据仍由 HD 索引记录。
- `site/{main,ui,storage,data,legacy-layout}.js`：TypeScript 生成物；`site/gallery.js` 为入口。

复编译和逐像素验收见 [人工操作手册](../docs/OPERATIONS.md#14-前端逐像素验收)。不要手改生成的 JavaScript。
