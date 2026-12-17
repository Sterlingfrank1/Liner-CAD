"""Command implementations for `lcad` that are not transactions: context and render."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

from .errors import InvalidArgument, LinerError, NotFound
from .model import check_name
from .runtime import LOG, SRC, TMP_DIR, build

SELECTION_TTL = 900.0  # seconds a Viewer selection stays actionable (H4); env override for tests
SELECTION_SUMMARY_THRESHOLD = 10

BRIEF_KINDS = (
    "view",
    "feature",
    "center",
    "dim",
    "note",
    "hatch",
    "section",
    "table",
    "table.cell",
    "logo",
    "raw",
    "import",
)
SNIPPETS = {
    "dim": [
        'd["{id}"].place(side="top")          # 换侧：top/bottom/left/right/inside',
        'd["{id}"].place(row=2)               # 换排',
        'd["{id}"].move(dy=3)                 # 沿外法向微调 3 mm',
        'd["{id}"].tol = "h7"                 # 改公差文字',
        'd["{id}"].suppress()                 # 删除',
    ],
    "note": ['d["{id}"].text = "新文字"', 'd["{id}"].place(dir=135)', 'd["{id}"].suppress()'],
    "edge": ['d["{id}"].role = "hidden"', 'd["{id}"].move(dx=1)'],
    "table": [
        'd["{id}"].place(at=(260, 120))      # 指定左下角位置（默认右对齐在标题栏上方）',
        'd["{id}"].set(cols={cols})         # 调整列宽（或 cols=None 自适应）/ wrap=True / row_height=...',
        'd["{id}"].suppress()                 # 删除整张表及全部单元格',
    ],
    "table.cell": ['d["{id}"].text = "新值"'],
    "logo": ['d["{id}"].set(width=20, align="center")'],
    "view": ['d["{id}"].move(dy=-5)'],
}


def brief(e) -> dict:
    out = {"id": e.id, "view": e.view}
    i = e._intent
    if e.kind == "dim":
        out.update(text=i["text"], type=i["type"], role=i["role"], side=e.side, row=e.row)
    elif e.kind == "table":
        out.update(title=i.get("title"), nrows=i.get("nrows"), ncols=i.get("ncols"))
    elif e.kind == "table.cell":
        out["text"] = i.get("text")
        if "table" in i:
            out["table"] = i["table"]
        if "row" in i:
            out.update(row=i["row"], col=i["col"], header=i.get("header"))
    elif e.kind == "logo":
        out.update(cell=i.get("cell"), path=i.get("path"))
    elif e.kind == "note":
        out["text"] = i.get("text")
    elif e.kind in ("feature", "center"):
        out["type"] = i.get("type")
        if e.kind == "feature":
            out["edges"] = len(i.get("edges", []))
    elif e.kind == "section":
        out.update(letter=i["letter"], cut_in=i["cut_in"])
    elif e.kind == "import":
        out.update(path=i["path"], counts=i["counts"])
    elif e.kind == "view":
        out.update(origin=e._resolved.get("origin"), bbox=e._resolved.get("bbox"))
    if e.status != "ok":
        out["status"] = e.status
    return out


def _source(dir, e):
    src = e.src or {}
    if src.get("file") == SRC and src.get("line"):
        lines = (Path(dir) / SRC).read_text(encoding="utf-8").splitlines()
        n = src["line"]
        lo, hi = max(1, n - 2), min(len(lines), n + 2)
        return [f"{k}: {lines[k - 1]}" for k in range(lo, hi + 1)]
    if src.get("edit"):
        log = (Path(dir) / "drawing.actions.jsonl").read_text(encoding="utf-8-sig").splitlines()
        n = src.get("line")
        if n and 0 < n <= len(log):
            return [f"drawing.actions.jsonl:{n}: {log[n - 1]}"]
    return []


def _selection_ttl() -> float:
    """Selection TTL in seconds; 0 (or a negative value) means it never expires (version check stays)."""
    raw = os.environ.get("LCAD_SELECTION_TTL")
    if not raw:
        return SELECTION_TTL
    try:
        return max(0.0, float(raw))
    except ValueError:
        return SELECTION_TTL


def _selection_age(seldoc):
    """Seconds since the Viewer wrote the selection, or None when the timestamp is unusable."""
    try:
        when = datetime.fromisoformat(str(seldoc.get("time")).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (datetime.now(UTC) - when).total_seconds())


def _fresh_selection(dir, seldoc):
    """The ids of an actionable selection; refuses (selection_stale) when it is gone or outdated."""
    ids = list(seldoc.get("ids") or [])
    hint = "请在 Viewer 里重新点选，或直接把 @ID 贴进对话；不要猜用户选的是什么"
    if not ids:
        raise InvalidArgument(
            "当前没有有效选中：selection.json 里没有元素", code="selection_stale", hint=hint
        )
    from .txn import git_edits

    selver = seldoc.get("version")
    edits = git_edits(Path(dir))
    head = f"e{edits[0][0]}" if edits else None
    if not selver or not head or selver != head:
        raise InvalidArgument(
            f"当前没有有效选中：选择来自 {selver or '未知版本'}，当前是 {head or '未知版本'}",
            code="selection_stale",
            hint=hint,
        )
    age = _selection_age(seldoc)
    ttl = _selection_ttl()
    if age is None:
        raise InvalidArgument(
            "当前没有有效选中：selection.json 缺少可用的选择时间",
            code="selection_stale",
            hint=hint,
        )
    if ttl and age > ttl:
        raise InvalidArgument(
            f"当前没有有效选中：选择已超过 {int(ttl)} 秒（超时）",
            code="selection_stale",
            hint=hint,
        )
    return ids, {"version": selver, "time": seldoc.get("time"), "ids": ids, "fresh": True}


#: separators that end an @ID: whitespace, the reference brackets and common list punctuation
_REF_STOP = set("（） \t\r\n，、；,;。")  # an @ID contains dots (D.d1): never split on them


def _refs_in(text):
    """(refs, dangling) of a pasted reference line.

    @ inside a matched （...） description is label text. If the line has an unmatched （, the refs
    after it would be swallowed: keep them as ``dangling`` so the caller can report, never drop them.
    """
    refs, dangling = [], []
    depth = 0
    i = 0
    while i < len(text):
        c = text[i]
        if c == "（":
            depth += 1
        elif c == "）":
            depth = max(0, depth - 1)
        elif c == "@":
            j = i + 1
            while j < len(text) and text[j] not in _REF_STOP:
                j += 1
            if j > i + 1:
                (refs if depth == 0 else dangling).append(text[i + 1 : j])
            i = j - 1
        i += 1
    if depth:  # unmatched opening bracket: surface the refs it would have swallowed
        refs.extend(dangling)
    else:
        dangling = []  # balanced line: anything inside brackets is label text
    return refs, dangling


def _clean_ids(items):
    """(ids, dangling) of pasted references / plain ids.

    Accepts one reference per argument, a pasted whole line ("@D.d1（...） @D.d2（...）"), or plain
    ids: Windows PowerShell needs the argument quoted, e.g. lcad context "@D.d1（Φ30k6，主视图）".
    """
    out, dangling = [], []
    for item in items:
        s = str(item).strip()
        refs, extra = _refs_in(s)
        out.extend(refs)
        dangling.extend(extra)
        if not refs and not extra:
            s = s.split("（", 1)[0].strip()
            if s:
                out.append(s)
    return out, dangling


def _sel_summary(
    ids: list[str],
    kinds_seq,
    seldoc: dict,
    selection: dict,
    *,
    notes: list[str] | None = None,
    stale_error=None,
) -> dict:
    """Summary payload for ``lcad context @sel`` when selection exceeds threshold."""
    kinds: dict[str, int] = {}
    for k in kinds_seq:
        kinds[k] = kinds.get(k, 0) + 1
    total = max(len(ids), int(seldoc.get("total") or 0))
    out = {
        "ok": True,
        "summary": True,
        "count": len(ids),
        "total": total,
        "truncated": bool(seldoc.get("truncated", False)),
        "kinds": kinds,
        "ids": ids,
        "items": [],
        "selection": selection,
        "hint": f"已选 {len(ids)} 个元素（超过 {SELECTION_SUMMARY_THRESHOLD} 个），仅返回摘要；"
        "按需用 lcad context <ID>... 查看详情",
    }
    if stale_error is not None:
        out["stale"] = True
        out["build_error"] = stale_error.to_dict()
        out["hint"] = "构建失败，以上为上一版 model.json 的选择摘要；先修好 drawing.py / 脚本"
    if notes:
        out["warning"] = "；".join(notes)
    return out


def context(dir, ids=()):
    dir = Path(dir)
    seldoc = None
    selection = None
    want_sel = bool(ids) and str(ids[0]).strip() == "@sel"
    ids, dangling = _clean_ids(ids[1:] if want_sel else ids)
    dangling_warning = ""
    if dangling:
        dangling_warning = "引用里有未配对的「（」，已保留其中的 @ID：" + "、".join(
            dict.fromkeys(dangling)
        )
    if want_sel:
        sel = dir / ".linercad" / "selection.json"
        hint = "请在 Viewer 里点选元素后重试，或直接把 @ID 贴进对话；不要猜"
        if not sel.exists():
            raise InvalidArgument(
                "当前没有有效选中：还没有 selection.json", code="selection_stale", hint=hint
            )
        seldoc = json.loads(sel.read_text(encoding="utf-8"))
        selected, selection = _fresh_selection(dir, seldoc)
        ids = selected + ids
    try:
        res = build(dir)
    except (
        LinerError
    ) as e:  # fall back to the last good model.json (M2: context works while broken)
        mp = dir / ".linercad" / "build" / "model.json"
        if not mp.exists():
            raise
        m = json.loads(mp.read_text(encoding="utf-8"))
        els = {x["id"]: x for x in m["elements"]}
        present = [els[i] for i in ids if i in els] if ids else []
        items = [{"element": el} for el in present]
        gone = [i for i in ids if i not in els] if ids else []
        if seldoc is not None and ids and not items:
            raise InvalidArgument(
                "当前没有有效选中：选中的元素在当前图中都已不存在"
                + (f"（{', '.join(gone)}）" if gone else ""),
                code="selection_stale",
                hint="请在 Viewer 里重新点选，或直接把 @ID 贴进对话；不要猜",
            )
        notes = []
        if seldoc is not None and gone:
            notes.append(f"已不存在：{', '.join(gone)}")
        if dangling_warning:
            notes.append(dangling_warning)
        if seldoc is not None and (
            max(len(present), int(seldoc.get("total") or 0)) > SELECTION_SUMMARY_THRESHOLD
        ):
            return _sel_summary(
                [el["id"] for el in present],
                (el.get("kind", "unknown") for el in present),
                seldoc,
                selection,
                notes=notes,
                stale_error=e,
            )
        out = {
            "ok": True,
            "stale": True,
            "build_error": e.to_dict(),
            "items": items,
            "elements": None if ids else sorted(els),
            "hint": "构建失败，以上是上一版 model.json；先修好 drawing.py / 脚本",
        }
        if notes:
            out["warning"] = "；".join(notes)
        if selection is not None:
            out["selection"] = selection
        return out
    d = res.d
    if not ids:
        groups = {}
        edges = {}
        for e in d._els.values():
            if e.kind == "edge":
                edges[e.view] = edges.get(e.view, 0) + 1
            elif e.kind in BRIEF_KINDS:
                groups.setdefault(e.kind, []).append(brief(e))
        from .txn import git_edits

        hist = [s for _, _, s, _ in git_edits(dir)[:10]]
        return {
            "ok": True,
            "drawing": {
                "sheet": d.sheet,
                "std": d.std_name,
                "scale": d.scale_text,
                "frame": list(d.template["frame"]),
            },
            "params": [d.P[n].to_dict(n) for n in d.P.names()],
            "elements": groups,
            "edges_per_view": edges,
            "findings": res.findings,
            "history": hist,
            "hint": "lcad context <ID> 看单个元素；查询无名几何用 d.q.lines(view=...).where(...).near(x, y)",
            **({"warning": dangling_warning} if dangling_warning else {}),
        }
    out = []
    warn = None
    if seldoc is not None:  # the elements themselves may have been removed by an uncommitted edit
        gone = [i for i in ids if i not in d]
        ids = [i for i in ids if i in d]
        if not ids:
            raise InvalidArgument(
                "当前没有有效选中：选中的元素在当前图中都已不存在"
                + (f"（{', '.join(gone)}）" if gone else ""),
                code="selection_stale",
                hint="请在 Viewer 里重新点选，或直接把 @ID 贴进对话；不要猜",
            )
        if gone:
            warn = f"已不存在：{', '.join(gone)}"
        notes = [x for x in (warn, dangling_warning) if x]
        if max(len(ids), int(seldoc.get("total") or 0)) > SELECTION_SUMMARY_THRESHOLD:
            return _sel_summary(ids, (d[i].kind for i in ids), seldoc, selection, notes=notes)
    for i in ids:
        e = d[i]
        b = e.bbox
        near = []
        if b:
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            r = max(b[2] - b[0], b[3] - b[1]) / 2 + 10
            near = [x.id for x in d.near(cx, cy, r=r) if x.id != e.id and x.kind not in ("frame",)][
                :12
            ]
        fmt = {"id": e.id}
        if e.kind == "table":
            cols = e.cols or [24.0] * e.ncols
            fmt["cols"] = [round(float(w), 1) for w in cols]
        snip = [s.format(**fmt) for s in SNIPPETS.get(e.kind, [])]
        out.append(
            {
                "element": e.to_dict(),
                "neighbors": near,
                "source": _source(dir, e),
                "snippet": ["def apply(d):", *("    " + s for s in snip)] if snip else [],
            }
        )
    res_ = {"ok": True, "items": out}
    if selection is not None:
        res_["selection"] = selection
    notes = [x for x in (warn, dangling_warning) if x]
    if notes:
        res_["warning"] = "；".join(notes)
    return res_


def render(dir, focus=None, out=None, dpi=None):
    from .render import render_png

    dir = Path(dir)
    res = build(dir)
    d = res.d
    W, H = d.template["size"]
    bbox = None
    if focus:
        e = d.get(focus)
        if e is None:
            raise NotFound(f"找不到元素 {focus}", id=focus, candidates=d._close_ids(focus))
        if not e.bbox:
            raise InvalidArgument(f"{focus} 没有图形，不能局部渲染", id=focus)
        m = 15.0
        b = e.bbox
        bbox = (b[0] - m, b[1] - m, b[2] + m, b[3] + m)
    tmp = dir / TMP_DIR
    tmp.mkdir(parents=True, exist_ok=True)
    name = f"render-{focus}.png" if focus else "render.png"
    path = Path(out) if out else tmp / name
    render_png(res.doc, (W, H), path, focus_bbox=bbox, focus_id=focus, dpi=dpi)
    from .txn import prune_tmp

    prune_tmp(dir)
    return {
        "ok": True,
        "png": str(path),
        "bbox": list(bbox) if bbox else [0, 0, W, H],
        "warnings": res.findings,
    }


def check(dir):
    """All findings of a fresh build, grouped by rule pack."""
    from .checks import RULES
    from .runtime import build

    res = build(dir)
    packs = {
        p: [] for p in ("drafting", "dimensioning", "tolerancing", "surface", "layout", "placement")
    }
    for f in res.findings:
        packs.setdefault(f.get("pack") or RULES.get(f["rule"], "layout"), []).append(f)
    errors = sum(1 for f in res.findings if f.get("severity") == "error")
    return {
        "ok": True,
        "errors": errors,
        "warnings": len(res.findings) - errors,
        "packs": packs,
        "opportunities": res.opportunities,
    }


def inspect_dxf(dir, file):
    """Survey a DXF (layers, entity statistics, extents, how it would import) plus a temporary PNG
    in ``<dir>/.linercad/tmp`` when ``dir`` is a drawing directory, else in the system temp dir."""
    from . import importdxf

    tmp = Path(dir) / TMP_DIR
    return importdxf.inspect(file, tmp if (Path(dir) / ".linercad").is_dir() else None)


def inspect(dir, file):
    """Inspect a DXF or PDF engineering drawing by file suffix (case-insensitive)."""
    suffix = Path(file).suffix.lower()
    if suffix == ".dxf":
        return inspect_dxf(dir, file)
    if suffix == ".pdf":
        from . import inspectpdf

        tmp = Path(dir) / TMP_DIR
        return inspectpdf.inspect(file, tmp if (Path(dir) / ".linercad").is_dir() else None)
    raise InvalidArgument(
        f"lcad inspect 只支持 .dxf 和 .pdf，不支持 {Path(file).name!r}",
        candidates=[".dxf", ".pdf"],
        values={"file": str(file), "suffix": suffix},
        hint="请传入 .dxf 或 .pdf 文件",
    )


def _skill_files():
    """{relative path: text} of the packaged skill: SKILL.md, pages/*.md, families/*.md."""
    from importlib import resources

    base = resources.files("linercad") / "skill"
    out = {"SKILL.md": (base / "SKILL.md").read_text(encoding="utf-8")}
    for sub in ("pages", "families"):
        d = base / sub
        if d.is_dir():
            for f in sorted(d.iterdir(), key=lambda x: x.name):
                if f.name.endswith(".md"):
                    out[f"{sub}/{f.name}"] = f.read_text(encoding="utf-8")
    return out


def _param_range_text(p):
    lo, hi = p.get("min"), p.get("max")
    if lo is not None and hi is not None:
        return f"（{lo}..{hi}）"
    if lo is not None:
        return f"（≥{lo}）"
    if hi is not None:
        return f"（≤{hi}）"
    return ""


def _template_section():
    """Live template list (project + user) appended to the skill."""
    from . import project as proj_mod
    from . import usertemplates

    lines = ["", "## 当前用户模板（含项目级；详情 lcad template list）", ""]
    items = []
    seen = set()
    proj = None
    try:
        proj = proj_mod.resolve_project(Path.cwd().resolve(), allow_create=False)
        if proj is not None:
            for item in usertemplates.list_all(
                root=proj.templates_dir, scope="project", project_root=proj.root
            ):
                items.append(item)
                seen.add(item["name"])
    except LinerError:
        proj = None
    try:
        for item in usertemplates.list_all(
            scope="user", project_root=proj.root if proj is not None else None
        ):
            if item["name"] not in seen:
                items.append(item)
    except LinerError:
        pass
    if not items:
        lines.append(
            "（暂无模板；lcad template save <名> [--scope project|user] --description … 把当前图纸沉淀成模板）"
        )
    else:
        for t in items:
            params = "、".join(
                f"{p.get('name')}={p.get('value')}{_param_range_text(p)}"
                for p in t.get("params", [])
            )
            desc = t.get("description") or "（无描述）"
            tag = f"@{t['tag']}" if t.get("tag") else ""
            lines.append(
                f"- `{t['name']}{tag}`（{t.get('scope', 'user')} / {t.get('trust', 'local')}）：{desc}；参数：{params or '—'}"
            )
        lines.append("")
        lines.append("匹配即从模板起步：lcad init <目录> --from <名> --set 参数=值 …")
    return "\n".join(lines)


def skill(family=None):
    """SKILL.md, a page (skill/pages/<name>.md) or a part-family card (skill/families/<name>.md)."""
    from .errors import NotFound

    files = _skill_files()
    live = _template_section()
    if family is None:
        return {"ok": True, "path": "SKILL.md", "text": files["SKILL.md"] + live}
    for sub in ("families", "pages"):
        key = f"{sub}/{family}.md"
        if key in files:
            text = files[key] + (live if family == "api" else "")
            return {"ok": True, "path": key, "text": text}
    names = sorted(k.split("/", 1)[1][:-3] for k in files if "/" in k)
    raise NotFound(f"没有分页或零件族卡片 {family!r}", candidates=names + ["install"])


MARK_BEGIN = "<!-- linercad:begin (lcad skill install) -->"
MARK_END = "<!-- linercad:end -->"
TARGETS = ("claude", "codex", "opencode", "generic", "dsh", "agy")


def _body(text):
    """SKILL.md without its YAML front matter."""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[end + 4 :].lstrip("\n")
    return text


def skill_install(target, dir="."):
    """Install the skill where an agent finds it (SPEC M3 §1.7): claude → .claude/skills/linercad/,
    opencode → .opencode/skills/linercad/, codex → a marked section of AGENTS.md, generic →
    LINERCAD.md, dsh → ~/.agents/skills/linercad/SKILL.md, agy →
    ~/.gemini/antigravity-cli/skills/linercad/SKILL.md. Pages stay reachable with
    ``lcad skill <page>``."""
    from .errors import InvalidArgument

    if target not in TARGETS:
        raise InvalidArgument(
            f"--target {target!r} 不对", candidates=list(TARGETS), values={"target": target}
        )
    root = Path.home() if target in ("dsh", "agy") else Path(dir)
    files = _skill_files()
    written = []

    def put(rel, text):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
        written.append(Path(rel).as_posix())

    if target == "dsh":
        put(".agents/skills/linercad/SKILL.md", files["SKILL.md"])
    elif target == "agy":
        put(".gemini/antigravity-cli/skills/linercad/SKILL.md", files["SKILL.md"])
    elif target in ("claude", "opencode"):
        base = ".claude/skills/linercad" if target == "claude" else ".opencode/skills/linercad"
        for rel, text in files.items():
            put(f"{base}/{rel}", text)
    elif target == "generic":
        put("LINERCAD.md", _body(files["SKILL.md"]))
    else:
        p = root / "AGENTS.md"
        old = p.read_text(encoding="utf-8") if p.is_file() else ""
        block = MARK_BEGIN + "\n" + _body(files["SKILL.md"]).rstrip() + "\n" + MARK_END
        if MARK_BEGIN in old and MARK_END in old:
            i = old.index(MARK_BEGIN)
            j = old.index(MARK_END) + len(MARK_END)
            new = old[:i] + block + old[j:]
        else:
            new = (old.rstrip("\n") + "\n\n" if old.strip() else "") + block + "\n"
        put("AGENTS.md", new)
    return {
        "ok": True,
        "target": target,
        "dir": str(root),
        "files": written,
        "hint": "分页与零件族卡片用 lcad skill <页> 读取",
    }


def template_import(dir, file, name):
    """Company DXF → ``templates/<name>.toml`` (enterprise overlay, SPEC M1 §6)."""
    from .dxfout import write_text_atomic
    from .std.importer import dump_toml, import_dxf

    check_name(name, "企业档名")
    data, notes = import_dxf(file)
    rel = f"templates/{name}.toml"
    head = f"# lcad template import {Path(file).name}\n"
    write_text_atomic(Path(dir) / rel, head + dump_toml(data))
    tb = data.get("title_block", {})
    return {
        "ok": True,
        "path": rel,
        "std": {k: sorted(v) for k, v in data.get("std", {}).items()},
        "title_block": {"size": tb.get("size"), "fields": sorted(tb.get("fields", {}))},
        "notes": notes,
        "hint": f'Drawing(..., overlay="{name}")；下一次 lcad build -m 会连同图纸源一起提交',
    }


# ---- user parameterised templates (H2) -------------------------------------------------------------


def _validate_template_dir(staged, manifest=None):
    """Build the staged template in a *fresh* interpreter (no cached local helpers); raise if bad."""
    import shutil
    import subprocess
    import sys
    import tempfile

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["LCAD_NO_VIEW"] = "1"
    with tempfile.TemporaryDirectory(prefix="lcad-val-") as td:
        work = Path(td) / "tpl"
        shutil.copytree(staged, work)
        base = work / "baseline.actions.jsonl"
        if base.is_file():
            (work / LOG).write_bytes(base.read_bytes())
        try:
            r = subprocess.run(
                [sys.executable, "-m", "linercad", "check"],
                cwd=work,
                capture_output=True,
                env=env,
                timeout=120,
            )
            out = json.loads(r.stdout.decode("utf-8"))
        except Exception as e:  # noqa: BLE001 - any failure means the template is not self-contained
            detail = getattr(e, "message", str(e))
            raise InvalidArgument(
                f"模板单独构建失败（新进程）：{detail}",
                hint="模板只打包 drawing.py / model.py / templates/ / assets/；把本地 helper 一起打包，或去掉依赖",
            ) from e
    if not out.get("ok"):
        raise InvalidArgument(
            f"模板单独构建失败（新进程）：{(out.get('error') or {}).get('message', '构建失败')}",
            hint="模板只打包 drawing.py / model.py / templates/ / assets/；把本地 helper 一起打包，或去掉依赖",
        )
    errors = out.get("errors") or 0
    if errors:
        packs = out.get("packs") or {}
        ids = [
            f.get("id")
            for pack in packs.values()
            for f in pack
            if f.get("severity") == "error" and f.get("id")
        ][:10]
        raise InvalidArgument(
            f"模板只保存构建层与语义基线，单独构建有 {errors} 个 error，不能作为模板",
            candidates=ids,
            hint="非语义操作（如增改几何）不随模板保存；先把这类改动并入 drawing.py 再 save",
        )


def save_template(
    dir,
    name,
    description="",
    force=False,
    *,
    scope=None,
    project=None,
    tag=None,
    dry_run=False,
    no_probe=False,
    force_probe_fail=False,
):
    """Save the current drawing as a reusable template (requires check 0 error)."""
    from . import project as proj_mod
    from . import txn, usertemplates

    if scope is not None and scope not in ("project", "user"):
        raise InvalidArgument(
            f"--scope {scope!r} 不支持",
            candidates=["project", "user"],
        )
    if scope == "user" and project is not None and str(project).strip():
        raise InvalidArgument("--scope user 不能同时指定 --project")

    name = usertemplates.validate_name(name)
    tag_clean = proj_mod.validate_tag(tag)
    dir = Path(dir)
    anchor = dir.resolve()

    if scope == "user":
        proj = None
        final_scope = "user"
        dest_root = usertemplates.home()
    elif scope == "project" or (project is not None and str(project).strip()):
        proj = proj_mod.resolve_project(anchor, project=project, allow_create=True)
        final_scope = "project"
        dest_root = proj.templates_dir
    else:
        proj = proj_mod.resolve_project(anchor, allow_create=False)
        if proj is not None:
            final_scope = "project"
            dest_root = proj.templates_dir
        else:
            final_scope = "user"
            dest_root = usertemplates.home()

    res = build(dir)
    errors = [f for f in res.findings if f.get("severity") == "error"]
    if errors:
        raise InvalidArgument(
            f"check 有 {len(errors)} 个 error，不能保存模板",
            candidates=[f.get("id") for f in errors if f.get("id")][:10],
            hint="先把 error 修好（lcad check 看详情），只允许带 warning 保存",
        )
    from .dxfout import external_images
    from .runtime import load_log

    extra_files = external_images(res.doc, anchor)
    warnings = []
    raw_ops = load_log(dir)
    if raw_ops:
        _, baseline_lines, baseline_stats = usertemplates.filter_baseline_ops(raw_ops)
        if baseline_stats["dropped"] > 0:
            samples_txt = "、".join(
                f"{s.get('op')}:{s.get('id')}" for s in baseline_stats["dropped_samples"]
            )
            warnings.append(
                f"基线过滤丢弃 {baseline_stats['dropped']} 条非语义操作（示例：{samples_txt}）"
            )
    else:
        baseline_lines = []
        baseline_stats = {"kept": 0, "dropped": 0, "dropped_samples": []}
    try:
        dirty = txn.dirty_sources(dir)
    except LinerError:  # a drawing without git (possible in tests / hand-made dirs) has no diff
        dirty = []
    if dirty:
        warnings.append("有未提交的源文件改动：按当前文件保存")

    probe_override = (
        {
            "builds": 0,
            "failed": [],
            "stale_semantic": [],
            "skipped": [],
            "scale_probes": [],
            "literal_leaks": [],
            "layout_regressions": [],
            "disabled": True,
        }
        if no_probe
        else None
    )
    on_ready = (lambda: proj_mod.ensure_project_dir(proj)) if proj is not None else None
    target_path = usertemplates.path(name, root=dest_root).resolve()
    manifest = usertemplates.save(
        dir,
        name,
        description,
        force,
        build_result=res,
        validate=_validate_template_dir,
        root=dest_root,
        tag=tag_clean,
        baseline_lines=baseline_lines,
        extra_files=extra_files,
        probe=probe_override,
        compute_hash=True,
        run_probe=not no_probe,
        force_probe_fail=force_probe_fail,
        dry_run=dry_run,
        on_ready=on_ready,
    )
    probe_res = manifest.get("probe") or {}
    if probe_res.get("failed") or probe_res.get("stale_semantic") or probe_res.get("literal_leaks"):
        warnings.append(
            f"参数自检存在问题（已按 --force-probe-fail 保留，failed={len(probe_res.get('failed', []))}, "
            f"stale_semantic={len(probe_res.get('stale_semantic', []))}, "
            f"literal_leaks={len(probe_res.get('literal_leaks', []))}）"
        )
    if probe_res.get("layout_regressions"):
        reg = probe_res["layout_regressions"]
        sample = "、".join(f"{r.get('rule')}/{r.get('id')}@{r.get('when')}" for r in reg[:3])
        warnings.append(f"参数探测出现 {len(reg)} 项新增布局告警（{sample}）")
    if probe_res.get("skipped"):
        warnings.append(f"参数边界自检达到上限，跳过 {len(probe_res['skipped'])} 个边界")
    out = {
        "ok": True,
        "scope": final_scope,
        "template": manifest,
        "baseline_stats": baseline_stats,
        "path": str(target_path),
        "hint": f"lcad init <新目录> --from {manifest['name']} --set 参数=值 一步出图",
    }
    if final_scope == "project" and proj is not None:
        out["project"] = str(proj.root)
        out["templates_dir"] = str(proj.templates_dir.resolve())
        out["marker_path"] = str(proj.marker_path.resolve())
        out["will_create_marker"] = not proj.marker_exists
    if dry_run:
        will_write = []
        if proj is not None and not proj.marker_exists:
            will_write.append(str(proj.marker_path.resolve()))
        will_write.extend(
            str((target_path / f).resolve())
            for f in [*manifest.get("files", []), usertemplates.MANIFEST]
        )
        out["dry_run"] = True
        out["will_write"] = will_write
    if warnings:
        out["warning"] = "；".join(warnings)
    return out


def template_list(dir=None, *, project=None):
    """List saved templates (project scope first, then user scope)."""
    from . import project as proj_mod
    from . import usertemplates

    anchor = Path(dir).resolve() if dir is not None else Path.cwd().resolve()
    proj = proj_mod.resolve_project(anchor, project=project, allow_create=False)
    items = []
    seen = set()
    if proj is not None:
        for item in usertemplates.list_all(
            root=proj.templates_dir, scope="project", project_root=proj.root
        ):
            items.append(item)
            seen.add(item["name"])
    for item in usertemplates.list_all(
        scope="user", project_root=proj.root if proj is not None else None
    ):
        if item["name"] in seen:
            item["shadowed"] = True
        items.append(item)
    return {
        "ok": True,
        "home": str(usertemplates.home()),
        "project": str(proj.root) if proj is not None else None,
        "project_templates_dir": str(proj.templates_dir.resolve()) if proj is not None else None,
        "note": "模板包内 drawing.py 与 baseline.actions.jsonl 是一个单元；只拷 drawing.py 会丢失基线修订层。",
        "templates": items,
    }
