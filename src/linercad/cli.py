"""`lcad` command line. Every command prints exactly one JSON object (SPEC §8.3).

Exit codes: 0 success, 1 transaction failed and rolled back, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import math
import sys

from . import __version__
from .errors import InvalidArgument, LinerError


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=1) + "\n")
    sys.stdout.flush()


class UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("add_help", False)
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def error(self, message):  # argparse calls this on bad usage
        raise UsageError(message)


COMMANDS = {
    "init": "新建图纸目录：lcad init <dir> [--from <范例|模板> | --from-dxf x.dxf] [--sheet A3] [--project <根>] [--scale <倍率>] [--set 参数=值 …] [--strict-bounds] [--png] [--ensure-viewer | --no-viewer] [--export <目录> [--formats dxf,pdf]]（查找顺序 项目 > 用户 > 范例；见 lcad template save/list）",
    "build": '重建产物；-m "<原话>" 时提交源文件改动；[--png] 同事务渲染 PNG 自检；[--ensure-viewer | --no-viewer]',
    "edit": '事务执行临时脚本：lcad edit <script.py> [-m "<用户原话>"] [--dry-run] [--png] [--ensure-viewer | --no-viewer]；--dry-run 试改不写日志/不提交，只出预览，可省略 -m（真实提交仍需 -m）；--png 同事务渲染 PNG 自检',
    "undo": "撤销某一轮：lcad undo eK [-m ...]",
    "context": "图纸摘要，或 lcad context <ID>... 看元素详情",
    "render": "出 PNG 自检：lcad render [--focus ID]",
    "check": "全部检查结果，按规则包分组（drafting / dimensioning / tolerancing / surface / layout）",
    "skill": "打印 SKILL.md；lcad skill <页|零件族> 打印分页或零件族卡片；lcad skill install --target claude|codex|opencode|generic|dsh|agy [--dir .] 装进 Agent 的工作目录（dsh 全局装到 ~/.agents/skills/linercad/，agy 全局装到 ~/.gemini/antigravity-cli/skills/linercad/）",
    "view": "打开 Viewer（本机 127.0.0.1）：lcad view [--port 8765] [--no-open]（默认端口被占自动回退空闲端口）",
    "log": "版本列表（每次成功修改一条，新的在前）：lcad log",
    "diff": "两个版本的差异：lcad diff e1 e3（编号 / 提交 / HEAD / 标签；缺省 B = 工作区）→ 增删改的 ID + 叠加 SVG",
    "export": "定稿：lcad export --to <目录> [--formats dxf,pdf]，标题栏加修订、提交并打标签 rev-A、rev-B …",
    "inspect": "看一份 DXF 或 PDF：lcad inspect x.dxf → 图层、实体统计、范围、导入映射和一张临时 PNG；lcad inspect x.pdf → 首页整页 PNG、文字层提取、矢量/图片统计和 2–4 张高分辨率局部裁剪 PNG",
    "template": "模板：lcad template import <file.dxf> --name <名> 生成企业档 templates/<名>.toml；lcad template save <名> [--scope project|user] [--project <根>] [--tag <标签>] [--description …] [--force] [--dry-run] [--no-probe] [--force-probe-fail]；lcad template list [--project <根>]",
}


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(prog="lcad", description="Liner-CAD harness CLI")
    p.add_argument("--version", action="store_true", help="版本号（JSON）")
    p.add_argument("-h", "--help", action="store_true", help="帮助（JSON）")
    p.add_argument("-C", dest="dir", default=".", help="图纸目录（默认当前目录）")
    sub = p.add_subparsers(dest="cmd", parser_class=_Parser)
    s = sub.add_parser("init")
    s.add_argument("path")
    s.add_argument("--from", dest="from_", default=None)
    s.add_argument("--from-dxf", dest="from_dxf", default=None)
    s.add_argument("--sheet", default=None)
    s.add_argument("--project", default=None)
    s.add_argument("--scale", type=float, default=None, help="等比缩放长度参数（需配合 --from）")
    s.add_argument(
        "--set",
        dest="set",
        nargs="+",
        default=None,
        metavar="参数=值",
        help="一步改模板参数，如 --set D=6 R=0.5",
    )
    s.add_argument("--strict-bounds", dest="strict_bounds", action="store_true")
    s.add_argument("--png", action="store_true")
    s.add_argument("--no-view", "--no-viewer", dest="no_view", action="store_true")
    s.add_argument("--ensure-viewer", dest="ensure_viewer", action="store_true")
    s.add_argument("--export", dest="export_to", default=None, metavar="目录")
    s.add_argument("--formats", dest="export_formats", default=None)
    s = sub.add_parser("build")
    s.add_argument("-m", dest="msg", default=None)
    s.add_argument("--png", action="store_true")
    s.add_argument("--no-view", "--no-viewer", dest="no_view", action="store_true")
    s.add_argument("--ensure-viewer", dest="ensure_viewer", action="store_true")
    s = sub.add_parser("edit")
    s.add_argument("script")
    s.add_argument("-m", dest="msg", default=None)
    s.add_argument("--dry-run", dest="dry_run", action="store_true")
    s.add_argument("--png", action="store_true")
    s.add_argument("--no-view", "--no-viewer", dest="no_view", action="store_true")
    s.add_argument("--ensure-viewer", dest="ensure_viewer", action="store_true")
    s = sub.add_parser("undo")
    s.add_argument("edit")
    s.add_argument("-m", dest="msg", default=None)
    s = sub.add_parser("context")
    s.add_argument("ids", nargs="*")
    s = sub.add_parser("render")
    s.add_argument("--focus", default=None)
    s.add_argument("-o", dest="out", default=None)
    s.add_argument("--dpi", type=int, default=None)
    sub.add_parser("check")
    s = sub.add_parser("view")
    s.add_argument("--port", type=int, default=None)
    s.add_argument("--no-open", action="store_true")
    sub.add_parser("log")
    s = sub.add_parser("diff")
    s.add_argument("a")
    s.add_argument("b", nargs="?", default=None)
    s = sub.add_parser("export")
    s.add_argument("--to", required=True)
    s.add_argument("--formats", default=None)
    s = sub.add_parser("skill")
    s.add_argument("family", nargs="?", default=None)
    s.add_argument("--target", default=None)
    s.add_argument("--dir", default=".")
    s = sub.add_parser("inspect")
    s.add_argument("file")
    ts = sub.add_parser("template").add_subparsers(dest="action", parser_class=_Parser)
    s = ts.add_parser("import")
    s.add_argument("file")
    s.add_argument("--name", required=True)
    s = ts.add_parser("save")
    s.add_argument("name")
    s.add_argument("--description", default="")
    s.add_argument("--force", action="store_true")
    s.add_argument("--scope", choices=("project", "user"), default=None)
    s.add_argument("--project", default=None)
    s.add_argument("--tag", default=None)
    s.add_argument("--dry-run", dest="dry_run", action="store_true")
    s.add_argument("--no-probe", dest="no_probe", action="store_true")
    s.add_argument("--force-probe-fail", dest="force_probe_fail", action="store_true")
    s = ts.add_parser("list")
    s.add_argument("--project", default=None)
    return p


def _parse_sets(pairs):
    """K=V pairs of lcad init --set → {name: number}; bad pairs fail before any directory is made."""
    if not pairs:
        return None
    out = {}
    for pair in pairs:
        k, sep, v = str(pair).partition("=")
        k = k.strip()
        if not sep or not k:
            raise InvalidArgument(f"--set {pair!r} 不是 参数=值", hint="例如 --set D=6 R=0.5")
        if k in out:
            raise InvalidArgument(f"--set 参数 {k!r} 重复")
        try:
            value = float(v)
        except ValueError as e:
            raise InvalidArgument(f"--set {k}={v} 的值不是数字") from e
        if not math.isfinite(value):
            raise InvalidArgument(f"--set {k}={v} 不是有限数字")
        out[k] = value
    return out


def _usage(message: str) -> int:
    emit(
        {
            "ok": False,
            "error": {
                "code": "usage",
                "message": message,
                "candidates": sorted(COMMANDS),
                "hint": "lcad --help 查看用法",
            },
        }
    )
    return 2


_VERSIONED_CMDS = frozenset(
    {
        "init",
        "build",
        "edit",
        "undo",
        "context",
        "render",
        "check",
        "log",
        "diff",
        "export",
        "inspect",
        "template",
    }
)


def _run(args, parser) -> int:
    from . import commands, txn, versions

    if args.help:
        emit({"ok": True, "help": parser.format_help(), "commands": COMMANDS})
        return 0
    if args.version:
        emit({"ok": True, "version": __version__})
        return 0
    if args.cmd is None:
        return _usage("缺少子命令")
    if (
        args.cmd in ("init", "build", "edit")
        and getattr(args, "no_view", False)
        and getattr(args, "ensure_viewer", False)
    ):
        return _usage("--ensure-viewer 与 --no-viewer / --no-view 不能同时使用")
    d = args.dir
    if args.cmd == "init":
        sets = _parse_sets(getattr(args, "set", None))
        out = txn.init(
            args.path,
            args.from_,
            args.sheet,
            args.from_dxf,
            sets=sets,
            project=getattr(args, "project", None),
            scale=getattr(args, "scale", None),
            strict_bounds=getattr(args, "strict_bounds", False),
            png=getattr(args, "png", False),
            export_to=getattr(args, "export_to", None),
            export_formats=getattr(args, "export_formats", None),
        )
    elif args.cmd == "build":
        out = txn.build_commit(d, args.msg, png=getattr(args, "png", False))
    elif args.cmd == "edit":
        out = txn.edit(
            d,
            args.script,
            args.msg,
            dry_run=getattr(args, "dry_run", False),
            png=getattr(args, "png", False),
        )
    elif args.cmd == "undo":
        out = txn.undo(d, args.edit, args.msg)
    elif args.cmd == "context":
        out = commands.context(d, args.ids)
    elif args.cmd == "view":
        from .viewer import serve

        serve(d, args.port, not args.no_open)
        return 0
    elif args.cmd == "log":
        out = {"ok": True, "log": versions.log(d)}
    elif args.cmd == "diff":
        out = versions.diff(d, args.a, args.b)
    elif args.cmd == "export":
        out = versions.export(d, args.to, args.formats)
    elif args.cmd == "check":
        out = commands.check(d)
    elif args.cmd == "skill":
        if args.family == "install":
            out = commands.skill_install(args.target, args.dir)
        else:
            out = commands.skill(args.family)
    elif args.cmd == "inspect":
        out = commands.inspect(d, args.file)
    elif args.cmd == "template":
        if args.action == "import":
            out = commands.template_import(d, args.file, args.name)
        elif args.action == "save":
            out = commands.save_template(
                d,
                args.name,
                args.description,
                args.force,
                scope=getattr(args, "scope", None),
                project=getattr(args, "project", None),
                tag=getattr(args, "tag", None),
                dry_run=getattr(args, "dry_run", False),
                no_probe=getattr(args, "no_probe", False),
                force_probe_fail=getattr(args, "force_probe_fail", False),
            )
        elif args.action == "list":
            out = commands.template_list(dir=d, project=getattr(args, "project", None))
        else:
            return _usage("lcad template 有子命令 import / save / list")
    else:
        out = commands.render(d, args.focus, args.out, args.dpi)
    # H3 / R1: build / edit starts or reuses the background Viewer. init starts it only when
    # --ensure-viewer is explicitly passed so plain init stays lightweight in scripts/tests.
    if out.get("ok") and (
        (args.cmd in ("build", "edit") and not getattr(args, "dry_run", False))
        or (args.cmd == "init" and getattr(args, "ensure_viewer", False))
    ):
        try:
            from .viewer import autostart

            view_dir = args.path if args.cmd == "init" else d
            ensure = bool(getattr(args, "ensure_viewer", False))
            no_view = bool(getattr(args, "no_view", False))
            if ensure:
                state = autostart(view_dir, disabled=False, open_browser=False, ensure=True)
            else:
                state = autostart(view_dir, disabled=no_view)
        except Exception as e:  # noqa: BLE001 - a Viewer problem must not fail the transaction
            state = {
                "url": None,
                "port": None,
                "opened": False,
                "error": f"{type(e).__name__}: {e}",
            }
        if state is not None:
            out["viewer"] = state
    if args.cmd in _VERSIONED_CMDS and isinstance(out, dict):
        out.setdefault("lcad_version", __version__)
    emit(out)
    return 0


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except UsageError as e:
        return _usage(f"用法错误：{e}")
    try:
        return _run(args, parser)
    except LinerError as e:
        emit(
            {
                "ok": False,
                "lcad_version": __version__,
                "rolled_back": args.cmd in ("edit", "undo", "build", "init", "export"),
                "error": e.to_dict(),
            }
        )
        return 1
    except Exception as e:  # the contract is one JSON object, even on bugs
        emit(
            {
                "ok": False,
                "lcad_version": __version__,
                "error": {"code": "internal", "message": f"{type(e).__name__}: {e}"},
            }
        )
        return 1
