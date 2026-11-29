# Chunmomo Gallery HD

独立高清图库程序，与 [旧版图库](https://github.com/menggou1/chunmomo-gallery) 并行维护，互不影响。

## 项目状态

已实现本地单册导入、内容寻址的 Release 附件发布、索引核验及静态图库。仓库包含 Windows/Linux 合成验收、手动云端处理及独立的 Pages 工作流。Git 中的默认索引为空，实际发布范围由维护者决定。

导入器识别改扩展名的 7z、嵌套 7zAES、连续分卷及图片目录。原图按字节保存，列表读取缩略图，预览和原图在交互时分别加载。

## 从哪里开始

进入本仓库，在 Windows PowerShell 启动管理工具。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1
```

菜单 `1` 检查环境，`2` 安装依赖，`3` 导入单册，`9` 本地预览。需要公开时，先用 `5` 查看目标 Release，再用 `7` 生成索引、`8` 核验、`12` 部署已推送的索引。完整路径、失败回退和验收数据见 [五分钟快速入门](docs/OPERATIONS.md#00-五分钟快速入门) 与 [当前开发进度](PLAN.md#当前进度2026-11-29)。

程序可按单册处理。自动批量队列、暂存资源管理及自动清理尚未实现。

## 文档

- [开发计划](PLAN.md)
- [架构设计](ARCHITECTURE.md)
- [AI 协作规范](AGENTS.md)
- [人工操作手册](docs/OPERATIONS.md)

## 权利与联系

图片来源、版权、授权、对外发布和侵权反馈由仓库维护者负责。测试使用具有third_party_leakage标识的及维护者明确指定的样本。新版索引使用来源标识 `third_party_leakage`。 [联系仓库维护者](https://github.com/menggou1)
