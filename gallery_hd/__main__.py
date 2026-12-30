import argparse
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

from .catalog import BATCH_ID, INDEX, LABELS, validate_index
from .download import fetch_source
from .exclusions import DEFAULT_RULES, Exclusions, add_rule, check_index
from .processor import find_images, password_value, prepare, verify_prepared
from .progress import Progress, SILENT, notice
from .release import GitHubRelease, apply_candidate, publish, verify_catalog
from .site import build_site
from .storage import GIB, Budget, GalleryError, exclusive, read_json, write_json
from .supervisor import supervise


def batch_id(value):
    if not BATCH_ID.fullmatch(value):
        raise argparse.ArgumentTypeError("批次 ID 须由小写字母、数字、下划线或连字符组成，且以字母或数字开头。")
    return value


def bounded(low, high):
    def value(raw):
        number = int(raw)
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"须为 {low} 到 {high} 之间的整数。")
        return number

    return value


def parser():
    cli = argparse.ArgumentParser(prog="python -m gallery_hd", description="独立高清图库导入与发布")
    cli.add_argument("--work", type=Path, default=Path("work"), help="本地工作目录，默认 work")
    cli.add_argument("--max-write-gib", type=bounded(1, 64), default=4, help="每次命令的写入上限，默认 4 GiB")
    cli.add_argument("--max-seconds", type=bounded(1, 3600), default=900, help="处理时间预算，默认 900 秒")
    commands = cli.add_subparsers(dest="command", required=True)
    task = commands.add_parser("prepare", help="解包、生成派生物及本地回执")
    task.add_argument("input", type=Path)
    task.add_argument("--batch", required=True, type=batch_id)
    task.add_argument("--title", help="兼容旧脚本；名称始终从实际图片最内层公共文件夹解析")
    task.add_argument("--source-label", choices=LABELS, required=True)
    task.add_argument("--password-file", type=Path)
    task.add_argument("--max-depth", type=bounded(0, 6), default=3)
    batch_commands = {
        "status": "读取批次状态",
        "verify": "校验本地附件",
        "publish": "追加附件、远端核验并更新索引",
        "index-release": "根据本地回执与已存在的远端附件重建索引",
    }
    for name, help_text in batch_commands.items():
        task = commands.add_parser(name, help=help_text)
        task.add_argument("--batch", required=True, type=batch_id)
        if name == "publish":
            task.add_argument("--recover-starters", action="store_true", help="核验并备份后替换同名异常 starter")
        if name in ("publish", "index-release"):
            task.add_argument("--release", required=True)
            task.add_argument("--index", type=Path, default=INDEX)
    task = commands.add_parser("apply-index", help="核验云端候选文件并合并指定相册")
    task.add_argument("--candidate", required=True, type=Path)
    task.add_argument("--album", required=True, type=batch_id)
    task.add_argument("--index", type=Path, default=INDEX)
    task = commands.add_parser("check-index", help="检查索引契约，可选核验远端附件")
    task.add_argument("--index", type=Path, default=INDEX)
    task.add_argument("--remote", action="store_true")
    task = commands.add_parser("build", help="构建静态站点或本地预览")
    task.add_argument("--index", type=Path, default=INDEX)
    task.add_argument("--batch", type=batch_id, help="使用本地批次生成预览")
    task.add_argument("--output", type=Path, default=Path("dist"))
    task.add_argument("--review", action="store_true", help="仅本地审查历史索引，不可用于 Pages 部署")
    task = commands.add_parser("fetch", help="从环境变量中的 HTTPS 地址流式下载并校验 SHA-256")
    task.add_argument("--sha256", required=True)
    task.add_argument("--output", type=Path, required=True)
    task.add_argument("--album", type=batch_id, required=True)
    task.add_argument("--source-label", choices=LABELS, required=True)
    task = commands.add_parser("queue", help="持久化队列及自动化入口")
    task.add_argument("operation", choices=("add", "upload", "local", "publish-local", "status", "cloud-status", "cloud-control", "retry", "cloud",
                                            "finalize", "disk", "cleanup-check", "cleanup", "restore", "pause", "resume", "deploy-check", "draft-diagnose", "draft-import", "draft-scan", "draft-import-all"))
    task.add_argument("files", nargs="*", type=Path)
    task.add_argument("--database", type=Path)
    task.add_argument("--password-file", type=Path)
    task.add_argument("--private-only", action="store_true")
    task.add_argument("--summary", action="store_true", help="仅输出本次云端处理摘要")
    task.add_argument("--job")
    task.add_argument("--mode", choices=("list", "pause", "resume", "retry"))
    task.add_argument("--apply", action="store_true", help="提交 cloud-control 变更，默认只预览")
    task.add_argument("--local-jobs", nargs="+", help="仅本地处理指定的超大包或原始分卷任务 ID")
    task.add_argument("--upload-jobs", nargs="+")
    task.add_argument("--tag")
    task.add_argument("--size", type=bounded(1, 2**31 - 1))
    task.add_argument("--transfer-seconds", type=bounded(1, 86400), help="本地上传、重试或发布的时间预算")
    task.add_argument("--recovery", type=Path)
    task.add_argument("--confirm")
    task.add_argument("--album")
    task.add_argument("--confirm-identity", action="store_true")
    task = commands.add_parser("filter-add", help="添加真实排除样本的内容指纹，不复制样本")
    task.add_argument("sample", type=Path)
    task.add_argument("--id", required=True)
    task.add_argument("--exclusions", type=Path, default=DEFAULT_RULES)
    task = commands.add_parser("filter-scan", help="只读扫描图片目录，生成排除及人工确认报告")
    task.add_argument("input", type=Path)
    task.add_argument("--report", type=Path, required=True)
    task.add_argument("--exclusions", type=Path, default=DEFAULT_RULES)
    task = commands.add_parser("filter-check-index", help="依据过滤报告检查索引是否残留广告")
    task.add_argument("--report", type=Path, required=True)
    task.add_argument("--index", type=Path, default=INDEX)
    task = commands.add_parser("metadata-scan", help="只读扫描已发布高清附件并核验索引摘要")
    task.add_argument("--albums", required=True, help="逗号分隔的相册编号，或 all")
    task.add_argument("--index", type=Path, default=INDEX)
    task.add_argument("--report", required=True, type=Path)
    task = commands.add_parser("metadata-prepare-repair", help="依据已核验的历史附件准备本地修复批次")
    task.add_argument("--batch", required=True, type=batch_id)
    task.add_argument("--scan-report", required=True, type=Path)
    task.add_argument("--index", type=Path, default=INDEX)
    task.add_argument("--source-archive", type=Path)
    task.add_argument("--source-sha256")
    task.add_argument("--source-bytes", type=bounded(1, 64 * GIB))
    task.add_argument("--password-file", type=Path)
    task = commands.add_parser("metadata-repair", help="扫描 GitHub 正式索引，或显式发布已验证的修复")
    task.add_argument("--albums", required=True, help="逗号分隔的相册编号，或 all")
    task.add_argument("--apply", action="store_true")
    task.add_argument("--source-tag", help="可选，指定单册已存在的原包草稿标签")
    return cli


def run(args, progress=SILENT, deadline=None):
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    batch = work / args.batch if getattr(args, "batch", None) else None
    if args.command == "status":
        return read_json(batch / "state.json")
    budget_root = args.output.resolve().parent if args.command in ("build", "fetch") else work
    budget_root.mkdir(parents=True, exist_ok=True)
    seconds = args.max_seconds
    if args.command == "queue":
        if args.transfer_seconds is not None:
            if args.operation not in ("upload", "retry", "publish-local"):
                raise GalleryError("传输预算仅用于本地上传、重试和发布。")
            seconds = args.transfer_seconds
    budget = Budget(budget_root, args.max_write_gib * GIB, seconds, progress=progress, deadline=deadline)
    if args.command == "queue":
        from .automation import run_queue
        return run_queue(args, work, budget)
    if args.command == "metadata-prepare-repair":
        import re
        from .metadata_repair import prepare_repair
        source = None
        if any((args.source_archive, args.source_bytes, args.source_sha256)):
            if not (args.source_archive and args.source_bytes and re.fullmatch(r"[0-9a-fA-F]{64}", args.source_sha256 or "")):
                raise GalleryError("核验原包须同时提供路径、实际字节数和完整 SHA-256。")
            source = args.source_archive.resolve(), (args.source_bytes, args.source_sha256.lower())
        return prepare_repair(read_json(args.index), read_json(args.scan_report), args.batch, batch,
                              budget, source=source, password=password_value(args.password_file))
    if args.command == "metadata-scan":
        from .metadata_repair import scan_catalog
        return scan_catalog(read_json(args.index), args.albums, args.report, work, budget)
    if args.command == "metadata-repair":
        from .metadata_repair import run_remote
        return run_remote(args.albums, args.apply, work, budget, password_value(None) if args.apply else None,
                          args.source_tag)
    if args.command == "filter-add":
        return add_rule(args.sample, args.id, args.exclusions)
    if args.command == "filter-scan":
        if args.report.exists():
            raise GalleryError("报告已存在；请选择新报告路径。")
        if args.report.resolve().is_relative_to(args.input.resolve()):
            raise GalleryError("报告须位于原始图片目录之外。")
        with tempfile.TemporaryDirectory(dir=work) as stage:
            images = find_images(args.input, Path(stage), None, budget, 0)
            _, report = Exclusions(args.exclusions).scan(images, budget)
        write_json(args.report, report)
        return {key: value for key, value in report.items() if key != "records"}
    if args.command == "filter-check-index":
        return check_index(read_json(args.index), read_json(args.report))
    if args.command == "prepare":
        index = prepare(
            args.input, batch, args.batch, args.title, args.source_label, password_value(args.password_file),
            budget, args.max_depth,
        )
        return {"batch": args.batch, "phase": "processing", "prepared": True, "photos": len(index["albums"][0]["photos"])}
    if args.command == "verify":
        with exclusive(batch / ".lock", budget):
            index, assets = verify_prepared(batch, budget)
        return {"verified": "local", "batch": args.batch, "photos": len(index["albums"][0]["photos"]), "assets": len(assets)}
    if args.command in ("publish", "index-release"):
        release = GitHubRelease(args.release, budget, recovery=work / "recovery"
                                if getattr(args, "recover_starters", False) else None)
        if args.index.resolve().is_relative_to(batch):
            raise GalleryError("公开索引必须位于批次工作目录之外。")
        index = publish(batch, args.index.resolve(), release, budget, upload_missing=args.command == "publish")
        return {"batch": args.batch, "phase": "indexed", "albums": len(index["albums"])}
    if args.command == "apply-index":
        return apply_candidate(args.candidate, args.index, args.album, budget)
    if args.command == "fetch":
        fetch_source(args.output.resolve(), args.sha256, budget)
        return {"downloaded": True, "sha256": args.sha256.lower()}
    if args.command == "build" and batch:
        with exclusive(batch / ".lock", budget):
            index, assets = verify_prepared(batch, budget)
            build_site(index, args.output.resolve(), batch / "prepared/assets", assets, budget)
        return {"built": True, "mode": "local", "albums": len(index["albums"])}
    index = read_json(args.index)
    validate_index(index)
    if args.command == "check-index":
        status = {"valid": True, "albums": len(index["albums"])}
        if args.remote:
            status["verifiedAssets"] = verify_catalog(index, budget)
        return status
    build_site(index, args.output.resolve(), review=args.review)
    return {"built": True, "mode": "review" if args.review else "public", "albums": len(index["albums"])}


def execute(args, deadline):
    try:
        with Progress() as progress:
            progress.phase("初始化工作目录及运行预算")
            result = run(args, progress, deadline)
    except KeyboardInterrupt:
        notice("操作已中断，请查看队列或批次状态后重试。")
        return 130
    except GalleryError as error:
        notice(f"错误：{error}")
        return 1
    except sqlite3.Error as error:
        notice(f"错误：本地队列数据库不可用（{type(error).__name__}）。请检查目录权限或等待其他写入结束后重试。")
        return 1
    except (OSError, ValueError, KeyError) as error:
        notice(f"错误：文件、路径或数据无法读取（{type(error).__name__}）。")
        return 1
    print(json.dumps(result, ensure_ascii=True), flush=True)
    return 0


def main():
    args = parser().parse_args()
    operation = getattr(args, "operation", "")
    seconds = args.max_seconds
    if operation in ("upload", "retry", "publish-local") and args.transfer_seconds is not None:
        seconds = args.transfer_seconds
    command_name = " ".join(filter(None, (args.command, operation)))
    notice(f"启动 {command_name} | 时间预算 {seconds} 秒")
    try:
        return supervise([sys.executable, "-u", "-m", "gallery_hd._worker", *sys.argv[1:]], seconds)
    except KeyboardInterrupt:
        notice("命令启动已中断。")
        return 130
    except OSError as error:
        notice(f"错误：无法启动处理进程（{type(error).__name__}）。")
        return 1


if __name__ == "__main__":
    sys.exit(main())
