"""Parameterised drawing templates (H2 + v0.1.3 R9–R12): project & user scopes.

A template directory never carries a ``kind`` field and never enters a drawing's own ``.git`` tree:

    <root>/<name>/
        drawing.py               the build layer, with Param(...) declarations
        baseline.actions.jsonl   optional solidified semantic revision ops (edit="e0")
        model.py                 optional (3D source / import helper)
        templates/               optional enterprise overlays
        template.json            manifest (schema=2)
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from . import __version__
from .errors import InvalidArgument, LinerError
from .runtime import SRC

MANIFEST = "template.json"
BASELINE_LOG = "baseline.actions.jsonl"
COPY_FILES = (SRC, "model.py")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
TRUST_EXTERNAL_WARNING = "模板含可执行 drawing.py，确认后再用"
SEMANTIC_OPS = frozenset({"accept", "general_tol", "rough_default"})
SEMANTIC_PREFIXES = ("D.", "N.", "G.", "R.", "DT.", "T.", "A.", "B.", "K.", "V.")
LENGTH_UNITS = frozenset({"mm", "cm", "m", "in"})
DEFAULT_PROBE_MAX_BUILDS = 32
DEFAULT_SCALE_FACTORS = (0.75, 1.25)


def home() -> Path:
    """Directory that holds all user templates (LCAD_TEMPLATES overrides it)."""
    env = os.environ.get("LCAD_TEMPLATES")
    if env:
        return Path(env).expanduser()
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "linercad" / "templates"


def path(name, root: Path | None = None) -> Path:
    name = str(name)
    if not NAME_RE.fullmatch(name):
        raise InvalidArgument(
            f"模板名 {name!r} 不合法",
            candidates=names(root=root),
            hint="用字母/数字开头，只含字母、数字、_ . -，最长 64 字符",
        )
    base = Path(root) if root is not None else home()
    return base / name


def exists(name, root: Path | None = None) -> bool:
    if not NAME_RE.fullmatch(str(name)):
        return False
    p = path(name, root=root)
    return (p / MANIFEST).is_file() and (p / SRC).is_file()


def names(root: Path | None = None) -> list[str]:
    base = Path(root) if root is not None else home()
    if not base.is_dir():
        return []
    out = []
    for p in base.iterdir():
        if not NAME_RE.fullmatch(p.name):
            continue  # .tmp-* / .old-* / .DS_Store: never let junk entries break list / init
        if exists(p.name, root=base):
            out.append(p.name)
    return sorted(out)


def _manifest_of(folder: Path) -> dict | None:
    try:
        doc = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def source_dir_of(doc: dict | None) -> str | None:
    """Read source directory string from either schema 1 (str) or schema 2 (dict) manifests."""
    if not isinstance(doc, dict):
        return None
    src = doc.get("source")
    if isinstance(src, dict):
        val = src.get("dir")
        return str(val) if val else None
    if isinstance(src, str) and src.strip():
        return src.strip()
    return None


def trust_info(
    doc: dict | None, *, scope: str, project_root: Path | None = None
) -> tuple[str, str | None]:
    """Classify template source trust: ``builtin`` / ``local`` / ``external`` + warning."""
    if scope == "example":
        return "builtin", None
    src_str = source_dir_of(doc)
    if not src_str:
        return "external", TRUST_EXTERNAL_WARNING
    try:
        src_p = Path(src_str).resolve()
    except OSError:
        return "external", TRUST_EXTERNAL_WARNING
    if project_root is not None:
        try:
            src_p.relative_to(Path(project_root).resolve())
            return "local", None
        except ValueError:
            return "external", TRUST_EXTERNAL_WARNING
    if src_p.exists():
        return "local", None
    return "external", TRUST_EXTERNAL_WARNING


def remove(name, root: Path | None = None) -> None:
    """Drop one template (used when save-time validation finds it is not self-contained)."""
    target = path(name, root=root) if NAME_RE.fullmatch(str(name)) else None
    if target is not None:
        shutil.rmtree(target, ignore_errors=True)


def info(name, root: Path | None = None) -> dict:
    folder = path(name, root=root)
    doc = _manifest_of(folder)
    if doc is None:
        raise InvalidArgument(f"没有模板 {name!r}", candidates=names(root=root))
    return doc


def list_all(
    root: Path | None = None,
    *,
    scope: str = "user",
    project_root: Path | None = None,
) -> list[dict]:
    """Manifests of saved templates under ``root`` (or user home), enriched for list display."""
    base = Path(root) if root is not None else home()
    out = []
    for n in names(root=base):
        folder = base / n
        doc = _manifest_of(folder)
        if doc is None:
            continue
        item = dict(doc)
        item.pop("kind", None)
        params = item.get("params") or []
        files = item.get("files") or []
        trust, warn = trust_info(item, scope=scope, project_root=project_root)
        item["scope"] = scope
        item.setdefault("tag", None)
        item["path"] = str(folder.resolve())
        item["param_count"] = len(params)
        item["has_baseline"] = (folder / BASELINE_LOG).is_file() or (BASELINE_LOG in files)
        item["trust"] = trust
        if warn:
            item["trust_warning"] = warn
        out.append(item)
    return out


def validate_name(name) -> str:
    name = str(name or "").strip()
    if not NAME_RE.fullmatch(name):
        raise InvalidArgument(
            f"模板名 {name!r} 不合法",
            hint="用字母/数字开头，只含字母、数字、_ . -，最长 64 字符",
        )
    from .txn import EXAMPLES

    if name in EXAMPLES:
        raise InvalidArgument(f"{name!r} 是内置范例名，请换一个模板名", candidates=list(EXAMPLES))
    return name


def _params_of(res) -> list[dict]:
    out = []
    for n in res.d.P.names():
        p = res.d.P[n].to_dict(n)
        out.append(
            {
                k: p.get(k)
                for k in ("name", "label", "value", "min", "max", "step", "unit", "tol", "rule")
                if p.get(k) is not None
            }
        )
    return out


def resolve_template(
    name: str,
    project_templates_dir: Path | None = None,
    *,
    allow_example: bool = True,
) -> tuple[str, Path | None]:
    """Resolve template by precedence: project > user > built-in example."""
    from .txn import EXAMPLES

    key = str(name)
    if NAME_RE.fullmatch(key):
        if project_templates_dir is not None and exists(key, root=project_templates_dir):
            return "project", path(key, root=project_templates_dir)
        if exists(key):
            return "user", path(key)
    if allow_example and key in EXAMPLES:
        return "example", None
    cands = []
    if project_templates_dir is not None:
        cands.extend(names(root=project_templates_dir))
    for n in names():
        if n not in cands:
            cands.append(n)
    for n in EXAMPLES:
        if n not in cands:
            cands.append(n)
    raise InvalidArgument(f"没有范例或用户模板（含项目模板）{name!r}", candidates=cands)


def is_semantic_op(rec: dict) -> bool:
    """True if a log op operates on policies or semantic IDs (safe to preserve across param changes)."""
    if rec.get("op") in SEMANTIC_OPS:
        return True
    rid = rec.get("id")
    return isinstance(rid, str) and rid.startswith(SEMANTIC_PREFIXES)


def filter_baseline_ops(ops: list[dict]) -> tuple[list[dict], list[str], dict]:
    """Keep semantic ops rewritten to ``edit="e0"``; return ``(kept_ops, lines, stats)``."""
    from . import record

    kept: list[dict] = []
    lines: list[str] = []
    dropped_samples: list[dict] = []
    dropped = 0
    for rec in ops:
        if is_semantic_op(rec):
            item = {
                "edit": "e0",
                "op": rec["op"],
                "id": rec.get("id"),
                "args": rec.get("args", {}),
                "_line": len(kept) + 1,
            }
            kept.append(item)
            lines.append(record.dumps(item))
        else:
            dropped += 1
            if len(dropped_samples) < 5:
                dropped_samples.append(
                    {
                        "line": rec.get("_line"),
                        "edit": rec.get("edit"),
                        "op": rec.get("op"),
                        "id": rec.get("id"),
                    }
                )
    return kept, lines, {"kept": len(kept), "dropped": dropped, "dropped_samples": dropped_samples}


def _norm_hash_val(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        r = round(float(v), 3)
        return 0.0 if r == 0 else r
    if isinstance(v, dict):
        return {str(k): _norm_hash_val(x) for k, x in sorted(v.items())}
    if isinstance(v, (list, tuple)):
        return [_norm_hash_val(x) for x in v]
    return v


def model_hash(d) -> str:
    """Canonical sha256 over sorted ``d._els`` (intent/resolved/refs/status, floats to 3 decimals)."""
    elements = [
        _norm_hash_val(
            {
                "id": e._id,
                "kind": e.kind,
                "intent": e._intent,
                "resolved": e.placement["resolved"],
                "refs": e._refs,
                "status": e._status,
            }
        )
        for e in sorted(d._els.values(), key=lambda x: x._id)
    ]
    payload = json.dumps(elements, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _compute_staged_model_hash(staged_dir: Path) -> str:
    from . import runtime

    with tempfile.TemporaryDirectory(prefix="lcad-hash-") as td:
        work = Path(td) / "tpl"
        shutil.copytree(staged_dir, work)
        base = work / BASELINE_LOG
        if base.is_file():
            (work / runtime.LOG).write_bytes(base.read_bytes())
        res = runtime.build(work, dxf=True)
        return model_hash(res.d)


def _clean_scaled_num(val: float, scale: float) -> float:
    scaled = float(f"{float(val) * float(scale):.10g}")
    return 0.0 if scaled == 0 else scaled


def _fmt_probe_num(val: float) -> str:
    v = float(val)
    if v == 0:
        return "0"
    if v.is_integer() and abs(v) < 1e16:
        return str(int(v))
    return f"{v:g}"


def _texts_of(d) -> dict[str, str]:
    """Snapshot note and non-title table cell texts for literal-leak detection."""
    out: dict[str, str] = {}
    for e in d._els.values():
        if e.kind == "note":
            out[e.id] = str(e._intent.get("text", ""))
        elif e.kind == "table.cell" and e._intent.get("table") != "title":
            out[e.id] = str(e._intent.get("text", ""))
    return out


def _layout_keys(findings: list[dict]) -> set[tuple[str, str, str]]:
    return {
        (str(f.get("pack", "")), str(f.get("rule", "")), str(f.get("id", "")))
        for f in findings
        if f.get("pack") in ("layout", "placement")
    }


def _detect_literal_leaks(
    base_texts: dict[str, str],
    new_texts: dict[str, str],
    changed_params: dict[str, tuple[float, float]],
) -> list[dict]:
    """Detect frozen note/table texts still containing old parameter default literals."""
    leaks: list[dict] = []
    for name, (v0, v1) in changed_params.items():
        if abs(float(v0) - float(v1)) <= 1e-9:
            continue
        num_str = _fmt_probe_num(v0)
        esc = re.escape(num_str)
        if float(v0).is_integer() and abs(float(v0)) <= 3:
            pat = re.compile(rf"(?:[RCΦØ⌀]\s*{esc}(?![\d.])|(?<![\d.]){esc}\s*(?:°|±))")
        else:
            pat = re.compile(rf"(?<![\d.]){esc}(?![\d.])")
        for eid, old_txt in base_texts.items():
            new_txt = new_texts.get(eid)
            if new_txt is None or new_txt != old_txt:
                continue
            if pat.search(old_txt):
                leaks.append(
                    {
                        "id": eid,
                        "param": name,
                        "default_value": float(v0),
                        "probed_value": float(v1),
                        "text": old_txt[:120],
                    }
                )
    return leaks


def probe_template(
    work_dir: Path,
    params: list[dict],
    max_builds: int = DEFAULT_PROBE_MAX_BUILDS,
    *,
    scale_factors: tuple[float, ...] = DEFAULT_SCALE_FACTORS,
) -> dict:
    """Evaluate param min/max bounds, multi-param scaling, literal leaks and layout regressions."""
    from . import runtime
    from .errors import ParamError

    work_src = Path(work_dir)
    with tempfile.TemporaryDirectory(prefix="lcad-probe-") as td:
        work = Path(td) / "tpl"
        shutil.copytree(work_src, work)
        base = work / BASELINE_LOG
        log_file = work / runtime.LOG
        if base.is_file() and not log_file.exists():
            log_file.write_bytes(base.read_bytes())

        base_texts: dict[str, str] = {}
        base_lay: set[tuple[str, str, str]] = set()
        defaults: dict[str, float] = {}
        for p in params or ():
            if p.get("name") and p.get("value") is not None:
                defaults[str(p["name"])] = float(p["value"])
        try:
            base_res = runtime.build(work, dxf=True)
            base_texts = _texts_of(base_res.d)
            base_lay = _layout_keys(base_res.findings)
        except Exception:  # noqa: BLE001 - baseline check runs before probe; guard anyway
            pass

        candidates: list[tuple[str, str, float]] = []
        for p in params or ():
            name = p.get("name")
            lo, hi = p.get("min"), p.get("max")
            if not name:
                continue
            if lo is not None and hi is not None and lo == hi:
                continue
            if lo is not None:
                candidates.append((str(name), "min", float(lo)))
            if hi is not None:
                candidates.append((str(name), "max", float(hi)))
        builds = 0
        failed: list[dict] = []
        stale_semantic: list[dict] = []
        skipped: list[dict] = []
        leaks_seen: set[tuple[str, str]] = set()
        literal_leaks: list[dict] = []
        lay_seen: set[tuple[str, str, str]] = set()
        layout_regressions: list[dict] = []

        def _record_leaks(
            new_texts: dict[str, str], changed: dict[str, tuple[float, float]]
        ) -> None:
            for item in _detect_literal_leaks(base_texts, new_texts, changed):
                key = (item["id"], item["param"])
                if key not in leaks_seen:
                    leaks_seen.add(key)
                    literal_leaks.append(item)

        def _record_layout(findings: list[dict], context_tag: str) -> int:
            added = 0
            for f in findings:
                if f.get("pack") not in ("layout", "placement"):
                    continue
                key = (str(f.get("pack", "")), str(f.get("rule", "")), str(f.get("id", "")))
                if key in base_lay:
                    continue
                added += 1
                if key not in lay_seen:
                    lay_seen.add(key)
                    layout_regressions.append(
                        {
                            "pack": key[0],
                            "rule": key[1],
                            "id": key[2],
                            "when": context_tag,
                            "message": f.get("message", ""),
                        }
                    )
            return added

        for name, bound, val in candidates:
            if builds >= max_builds:
                skipped.append({"param": name, "bound": bound, "value": val})
                continue
            builds += 1
            try:
                res = runtime.build(work, params={name: val}, dxf=True)
            except Exception as e:  # noqa: BLE001
                failed.append(
                    {
                        "param": name,
                        "bound": bound,
                        "value": val,
                        "reason": f"{type(e).__name__}: {e}",
                    }
                )
                continue
            errs = [f for f in res.findings if f.get("severity") == "error"]
            if errs:
                failed.append(
                    {
                        "param": name,
                        "bound": bound,
                        "value": val,
                        "reason": f"check 有 {len(errs)} 个 error",
                        "rules": [f.get("rule") for f in errs[:5]],
                    }
                )
            for s in res.stale:
                if is_semantic_op(s):
                    stale_semantic.append(
                        {
                            "param": name,
                            "bound": bound,
                            "value": val,
                            "id": s.get("id"),
                            "op": s.get("op"),
                            "reason": s.get("reason"),
                        }
                    )
            if base_texts and name in defaults:
                _record_leaks(_texts_of(res.d), {name: (defaults[name], val)})
            _record_layout(res.findings, f"{name}={bound}:{_fmt_probe_num(val)}")

        scale_probes: list[dict] = []
        src_path = work / SRC
        src_text = src_path.read_text(encoding="utf-8") if src_path.is_file() else ""
        scalable_exist = any(
            (p.get("unit", "mm") if p.get("unit", "mm") is not None else "") in LENGTH_UNITS
            and p.get("value") is not None
            and float(p["value"]) > 0
            and not (
                p.get("min") is not None
                and p.get("max") is not None
                and float(p["min"]) == float(p["max"])
            )
            for p in (params or ())
        )
        if scalable_exist and scale_factors and src_text:
            for factor in scale_factors:
                sdir = Path(td) / f"scale-{str(factor).replace('.', '_')}"
                shutil.copytree(work, sdir)
                try:
                    scaled_text, scaled_recs = apply_scale(
                        src_text, factor, folder=work, params_meta=params
                    )
                except LinerError as e:
                    scale_probes.append(
                        {
                            "factor": float(factor),
                            "ok": False,
                            "status": "failed",
                            "reason": e.message,
                        }
                    )
                    failed.append(
                        {
                            "param": "__scale__",
                            "bound": f"{factor:g}x",
                            "value": float(factor),
                            "reason": e.message,
                        }
                    )
                    continue
                if not scaled_recs:
                    continue
                (sdir / SRC).write_text(scaled_text, encoding="utf-8", newline="\n")
                try:
                    sres = runtime.build(sdir, dxf=True)
                except ParamError as e:
                    if isinstance(getattr(e, "values", None), dict) and "rule" in e.values:
                        scale_probes.append(
                            {
                                "factor": float(factor),
                                "ok": False,
                                "status": "rule_limited",
                                "reason": e.message,
                            }
                        )
                        continue
                    scale_probes.append(
                        {
                            "factor": float(factor),
                            "ok": False,
                            "status": "failed",
                            "reason": f"{type(e).__name__}: {e}",
                        }
                    )
                    failed.append(
                        {
                            "param": "__scale__",
                            "bound": f"{factor:g}x",
                            "value": float(factor),
                            "reason": f"{type(e).__name__}: {e}",
                        }
                    )
                    continue
                except Exception as e:  # noqa: BLE001
                    scale_probes.append(
                        {
                            "factor": float(factor),
                            "ok": False,
                            "status": "failed",
                            "reason": f"{type(e).__name__}: {e}",
                        }
                    )
                    failed.append(
                        {
                            "param": "__scale__",
                            "bound": f"{factor:g}x",
                            "value": float(factor),
                            "reason": f"{type(e).__name__}: {e}",
                        }
                    )
                    continue

                serrs = [f for f in sres.findings if f.get("severity") == "error"]
                for s in sres.stale:
                    if is_semantic_op(s):
                        stale_semantic.append(
                            {
                                "param": "__scale__",
                                "bound": f"{factor:g}x",
                                "value": float(factor),
                                "id": s.get("id"),
                                "op": s.get("op"),
                                "reason": s.get("reason"),
                            }
                        )
                if base_texts:
                    _record_leaks(
                        _texts_of(sres.d),
                        {r["name"]: (r["old_value"], r["new_value"]) for r in scaled_recs},
                    )
                new_lay = _record_layout(sres.findings, f"scale={factor:g}x")
                if serrs:
                    rules = [f.get("rule") for f in serrs[:5]]
                    scale_probes.append(
                        {
                            "factor": float(factor),
                            "ok": False,
                            "status": "failed",
                            "errors": len(serrs),
                            "rules": rules,
                        }
                    )
                    failed.append(
                        {
                            "param": "__scale__",
                            "bound": f"{factor:g}x",
                            "value": float(factor),
                            "reason": f"整体缩放 {factor:g}x check 有 {len(serrs)} 个 error",
                            "rules": rules,
                        }
                    )
                else:
                    scale_probes.append(
                        {
                            "factor": float(factor),
                            "ok": True,
                            "errors": 0,
                            "new_layout_warnings": new_lay,
                        }
                    )

        return {
            "builds": builds,
            "failed": failed,
            "stale_semantic": stale_semantic,
            "skipped": skipped,
            "scale_probes": scale_probes,
            "literal_leaks": literal_leaks,
            "layout_regressions": layout_regressions,
        }


def save(
    source_dir,
    name,
    description="",
    force=False,
    build_result=None,
    validate=None,
    *,
    root: Path | None = None,
    tag: str | None = None,
    baseline_lines: list[str] | None = None,
    extra_files: list[tuple[str, Path]] = (),
    probe: dict | None = None,
    model_hash: str | None = None,
    compute_hash: bool = False,
    run_probe: bool = False,
    force_probe_fail: bool = False,
    dry_run: bool = False,
    on_ready=None,
) -> dict:
    """Package ``source_dir`` build layer (+ optional baseline / assets) into ``root / name``."""
    name = validate_name(name)
    source_dir = Path(source_dir)
    drawing = source_dir / SRC
    if not drawing.is_file():
        raise InvalidArgument(
            f"{source_dir} 里没有 {SRC}", hint="在图纸目录里运行 lcad template save"
        )
    dest_root = Path(root) if root is not None else home()
    target = path(name, root=dest_root)
    if target.exists() and not force and not dry_run:
        raise InvalidArgument(
            f"模板 {name!r} 已存在",
            candidates=names(root=dest_root),
            hint="加 --force 覆盖，或换一个名字",
        )
    with tempfile.TemporaryDirectory(prefix=f"lcad-tpl-{name}-") as td:
        tmp = Path(td)
        copied = [SRC]
        shutil.copyfile(drawing, tmp / SRC)
        for extra in COPY_FILES[1:]:
            if (source_dir / extra).is_file():
                shutil.copyfile(source_dir / extra, tmp / extra)
                copied.append(extra)
        overlay = source_dir / "templates"
        if overlay.is_dir():
            for f in sorted(overlay.rglob("*")):
                if f.is_file():
                    rel = f.relative_to(source_dir).as_posix()
                    dst = tmp / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(f, dst)
                    copied.append(rel)
        for rel, src_path in extra_files:
            rel_posix = Path(rel).as_posix()
            dst = (tmp / rel_posix).resolve()
            dst.relative_to(tmp.resolve())
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src_path, dst)
            if rel_posix not in copied:
                copied.append(rel_posix)
        if baseline_lines:
            text = "".join(ln + "\n" for ln in baseline_lines)
            (tmp / BASELINE_LOG).write_text(text, encoding="utf-8", newline="\n")
            copied.append(BASELINE_LOG)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        manifest = {
            "schema": 2,
            "lcad_version": __version__,
            "name": name,
            "tag": tag,
            "description": str(description or "").strip(),
            "created": now,
            "source": {"dir": str(source_dir.resolve()), "created": now},
            "files": copied,
            "params": _params_of(build_result) if build_result is not None else [],
            "model_hash": model_hash,
            "probe": probe,
        }
        (tmp / MANIFEST).write_text(
            json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
        if validate is not None:
            validate(tmp, manifest)
        if compute_hash and manifest.get("model_hash") is None:
            manifest["model_hash"] = _compute_staged_model_hash(tmp)
        if run_probe and manifest.get("probe") is None:
            probe_res = probe_template(tmp, manifest["params"])
            manifest["probe"] = probe_res
            leaks = probe_res.get("literal_leaks") or []
            if (
                probe_res["failed"] or probe_res["stale_semantic"] or leaks
            ) and not force_probe_fail:
                parts = [
                    f"{len(probe_res['failed'])} 项构建/检查失败",
                    f"{len(probe_res['stale_semantic'])} 项语义基线失效",
                ]
                if leaks:
                    sample = "、".join(
                        f"{x['id']}({x['param']}={_fmt_probe_num(x['default_value'])})"
                        for x in leaks[:4]
                    )
                    parts.append(f"{len(leaks)} 处硬编码旧值泄漏（{sample}）")
                raise InvalidArgument(
                    f"保存前参数自检失败（{'，'.join(parts)}）",
                    values={"probe": probe_res},
                    hint="修复参数范围 / Param.rule / 基线引用，并将硬编码注释改为 f-string 绑定参数，或使用 --force-probe-fail 强制保存",
                )
        (tmp / MANIFEST).write_text(
            json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
        if dry_run:
            return manifest
        if callable(on_ready):
            on_ready()
        dest_root.mkdir(parents=True, exist_ok=True)
        staged = dest_root / f".{name}.tmp-{os.getpid()}"
        shutil.rmtree(staged, ignore_errors=True)
        shutil.copytree(tmp, staged)
        backup = None
        if target.exists():
            backup = dest_root / f".{name}.old-{os.getpid()}"
            shutil.rmtree(backup, ignore_errors=True)
            target.replace(backup)
        try:
            staged.replace(target)
        except BaseException:
            if backup is not None and not target.exists():
                backup.replace(target)
            shutil.rmtree(staged, ignore_errors=True)
            raise
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)
        return manifest


def init_files(name, *, folder: Path | None = None) -> list[tuple[str, bytes]]:
    """[(relative path, bytes)] of a saved template (excluding ``template.json`` and baseline)."""
    if folder is None:
        if not exists(name):
            raise InvalidArgument(
                f"没有用户模板 {name!r}",
                candidates=names(),
                hint="lcad template list 查看已保存模板",
            )
        folder = path(name)
    else:
        folder = Path(folder)
    files: list[tuple[str, bytes]] = []
    folder_res = folder.resolve()
    manifest = _manifest_of(folder)
    if manifest and isinstance(manifest.get("files"), list):
        for rel in manifest["files"]:
            if rel in (MANIFEST, BASELINE_LOG):
                continue
            p = (folder / rel).resolve()
            try:
                p.relative_to(folder_res)
            except ValueError as e:
                raise InvalidArgument(f"模板文件越界：{rel}") from e
            if p.is_file():
                files.append((Path(rel).as_posix(), p.read_bytes()))
        return files
    for rel in (SRC, "model.py"):
        p = folder / rel
        if p.is_file():
            files.append((rel, p.read_bytes()))
    overlay = folder / "templates"
    if overlay.is_dir():
        for f in sorted(overlay.rglob("*")):
            if f.is_file():
                files.append((f.relative_to(folder).as_posix(), f.read_bytes()))
    return files


def apply_scale(
    text: str,
    scale: float,
    *,
    template_name=None,
    folder: Path | None = None,
    params_meta: list[dict] | None = None,
) -> tuple[str, list[dict]]:
    """Scale all literal length parameters (``unit`` in ``LENGTH_UNITS``) by ``scale``."""
    from .viewer import _UNSET, extract_param_defs, rewrite_param_spec

    try:
        factor = float(scale)
    except (TypeError, ValueError) as e:
        raise InvalidArgument(f"--scale {scale!r} 不是数字") from e
    if not math.isfinite(factor) or factor <= 0:
        raise InvalidArgument(f"--scale {factor:g} 必须是大于 0 的有限数字")

    manifest_units: dict[str, str | None] = {}
    if params_meta:
        for p in params_meta:
            if p.get("name") and "unit" in p:
                manifest_units[str(p["name"])] = p.get("unit")
    elif folder is not None:
        doc = _manifest_of(Path(folder))
        if doc:
            for p in doc.get("params", []):
                if p.get("name") and "unit" in p:
                    manifest_units[str(p["name"])] = p.get("unit")

    pdefs = extract_param_defs(text)
    scaled_records: list[dict] = []
    for p in pdefs:
        name = p["name"]
        unit = manifest_units.get(name, p["unit"])
        if unit is None:
            unit = ""
        if unit not in LENGTH_UNITS or not p["has_value_literal"]:
            continue
        old_val = float(p["value"])
        new_val = _clean_scaled_num(old_val, factor)
        new_min = _clean_scaled_num(p["min"], factor) if p["min"] is not None else _UNSET
        new_max = _clean_scaled_num(p["max"], factor) if p["max"] is not None else _UNSET
        new_step = _clean_scaled_num(p["step"], factor) if p["step"] is not None else _UNSET
        text, _ = rewrite_param_spec(
            text,
            name,
            value=new_val,
            min_val=new_min,
            max_val=new_max,
            step_val=new_step,
        )
        scaled_records.append(
            {
                "name": name,
                "old_value": old_val,
                "new_value": new_val,
                "unit": unit,
            }
        )
    return text, scaled_records


def apply_sets(
    text: str,
    sets: dict,
    template_name=None,
    *,
    folder: Path | None = None,
    relax_bounds: bool = True,
    relaxed_out: list[dict] | None = None,
) -> str:
    """Rewrite Param defaults of name=Param(<literal>, ...); optionally relax literal bounds."""
    if not sets:
        return text
    from .viewer import _UNSET, rewrite_param_spec

    for name, value in sets.items():
        try:
            text, meta = rewrite_param_spec(text, name, value=value)
        except LinerError as e:
            candidates = []
            if folder is not None:
                doc = _manifest_of(Path(folder))
                if doc:
                    candidates = [p.get("name") for p in doc.get("params", [])]
            elif template_name:
                try:
                    candidates = [p.get("name") for p in info(template_name).get("params", [])]
                except LinerError:
                    pass
            if not candidates:
                candidates = re.findall(r"([A-Za-z_]\w*)\s*=\s*Param\s*\(", text)
            raise InvalidArgument(
                f"--set {name}={value:g} 不能应用：{e.message}",
                candidates=[c for c in candidates if c],
                hint=e.hint,
            ) from e
        if relax_bounds:
            v = float(value)
            old_min = meta.get("old_min")
            old_max = meta.get("old_max")
            new_min = v if (old_min is not None and v < float(old_min)) else _UNSET
            new_max = v if (old_max is not None and v > float(old_max)) else _UNSET
            if new_min is not _UNSET or new_max is not _UNSET:
                text, _ = rewrite_param_spec(text, name, min_val=new_min, max_val=new_max)
                if relaxed_out is not None:
                    relaxed_out.append(
                        {
                            "name": name,
                            "value": v,
                            "old_min": old_min,
                            "old_max": old_max,
                            "new_min": v if new_min is not _UNSET else old_min,
                            "new_max": v if new_max is not _UNSET else old_max,
                        }
                    )
    return text
