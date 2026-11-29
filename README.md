# Chunmomo Gallery HD

独立高清图库程序，与 [旧版图库](https://github.com/menggou1/chunmomo-gallery) 并行维护，互不影响。

## 项目状态

已实现本地单册导入、Release 附件发布、索引核验及静态图库。仓库包含 Windows/Linux 基础 CI、单册云端处理及独立的 Pages 工作流。公开索引包含维护者审阅并决定发布的相册。

导入器识别改扩展名的 7z、嵌套 7zAES、连续分卷及图片目录。原图按字节保存，列表读取缩略图，预览和原图在交互时分别加载。前端直接复用旧版源码及完全相同的 CSS，恢复搜索、排序、收藏、最近浏览、主题、移动端和大图键盘/触摸导航；查看器沿用原有布局，仅增加图片版本选择。

处理前默认启用 [内容排除规则](filters/exclusions.json)：SHA-256 精确匹配，dHash256、aHash256 与颜色指纹联合识别缩放和重编码。高置信度排除，疑似匹配阻止生成并进入人工确认；源文件保持只读。添加真实样本、查看报告及恢复误排见 [广告过滤专题](docs/OPERATIONS.md#13-广告图片内容过滤)。样本原图不入库。

本专题的实际验收、截图及差异统计见 [独立验收记录](docs/acceptance/ui-parity-resource-filter.md)。复跑方法见 [前端像素验收](docs/OPERATIONS.md#14-前端逐像素验收)。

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

图片来源及权利说明见 [资源说明](docs/RESOURCES.md)。有关授权、版权及侵权反馈，请通过 [提交 Issue](https://github.com/menggou1/chunmomo-gallery-hd/issues/new) 联系仓库维护者。

### 资源标识制度

| 来源标识 | 发布权限 |
| --- | --- |
| `third_party_leakage` | 禁止发布 |
| `authorized` | 具备相应许可且经维护者批准后发布 |
| `synthetic` | 经维护者批准后发布 |
| `public` | 已核实公开再分发许可后，无需逐次批准 |
| 缺失或未知标识 | 禁止发布 |

### 编号制度

| 编号范围 | 分类与权限 |
| --- | --- |
| 001–500 | 授权登记区，按标识及许可记录判断 |
| 501–900 | 保留编号区，禁止自动分配及发布 |
| 901 及以上 | 未授权隔离区，禁止修改及发布 |

编号否决权优先于来源标识。来源标识不等于授权证明。上述分级制度为后续实现规范，现有运行时门禁尚未完整实现，详见 [AI 协作规范](AGENTS.md)。

## 相册与附件命名

相册显示名自动取图包内实际图片所在的最内层公共文件夹名称，管理菜单不再要求手填。附件按广告过滤后的旧版顺序编号，同源三版本分别为 `001-original.jpg`（原图）、`001-preview.webp`（预览）、`001-thumbnail.webp`（缩略图）。SHA-256 继续保存在索引中用于完整性验证。

相册 Release Tag 使用 `album-<相册ID>-hd-v<修订号>`，例如 `album-002-hd-v1`；内容变化递增修订号，不覆盖同名不同内容附件、不移动旧 Tag。迁移、恢复和验收见 [命名规范与已发布相册迁移](docs/OPERATIONS.md#15-release-命名规范与迁移)。
