# Chunmomo Gallery HD

独立高清图库程序，与 [旧版图库](https://github.com/menggou1/chunmomo-gallery) 并行维护，互不影响。

## 项目状态

已实现本地单册导入、内容寻址的 Release 附件发布、索引核验及静态图库。仓库包含 Windows/Linux 合成验收、手动云端处理及独立的 Pages 工作流。Git 中的默认索引为空，实际发布范围由维护者决定。

导入器识别改扩展名的 7z、嵌套 7zAES、连续分卷及图片目录。原图按字节保存，列表读取缩略图，预览和原图在交互时分别加载。

当前阶段：基础功能已实现，合成 CI 与空索引 Pages 部署通过，远程资源联调待验收。自动批量队列及自动清理尚未实现。详见 [当前开发进度](PLAN.md#当前进度2026-11-29)。

## 文档

- [开发计划](PLAN.md)
- [架构设计](ARCHITECTURE.md)
- [AI 协作规范](AGENTS.md)
- [人工操作手册](docs/OPERATIONS.md)

## 权利与联系

图片来源、版权、授权、对外发布和侵权反馈由仓库维护者负责。测试使用具有third_party_leakage标识的及维护者明确指定的样本。新版索引使用来源标识 `third_party_leakage`。 [联系仓库维护者](https://github.com/menggou1)
