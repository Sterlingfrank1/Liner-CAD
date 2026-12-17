"""Tests for template-save anti-hardcode probing, soft bounds, proportional scaling, and one-shot init."""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

import linercad
from linercad import commands, viewer

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

GRINDING_HEAD_TEMPLATE_SRC = '''"""Clean scale-aware grinding-head template for template-reuse tests."""

import math

from linercad import Drawing, Param

d = Drawing(sheet="A3", std="GB", scale="2:1")

P = d.params(
    D=Param(7, min=5, max=9, unit="mm", label="柄部直径", tol="0/-0.02"),
    Lb=Param(48, min=36, max=60, unit="mm", label="柄部圆柱长"),
    alpha=Param(75, min=60, max=85, unit="deg", label="锥角"),
    Rb=Param(1.2, min=0.6, max=2.0, unit="mm", label="过渡圆角"),
    Dt=Param(1.8, min=1.5, max=2.6, unit="mm", label="端部直径"),
    Dc=Param(1.1, min=0.8, max=1.3, unit="mm", label="磨头芯径", tol="0/-0.2", rule="Dc < Dt"),
    p=Param(0.95, min=0.8, max=1.15, unit="mm", label="磨粒节距"),
    g=Param(0.19, min=0.12, max=0.28, unit="mm", label="磨粒槽宽"),
    beta=Param(61.3, min=50, max=70, unit="deg", label="磨粒底部锥角"),
    Rr=Param(0.07, min=0.04, max=0.1, unit="mm", label="磨粒圆角"),
    c=Param(0.6, min=0.3, max=1.2, unit="mm", label="端部倒角"),
)

D = float(P.D)
Lb = float(P.Lb)
alpha = float(P.alpha)
Rb = float(P.Rb)
Dt = float(P.Dt)
Dc = float(P.Dc)
pitch = float(P.p)
gap = float(P.g)
beta = float(P.beta)
Rr = float(P.Rr)
cham = float(P.c)

N_RIDGE = 6
L_REF = 0.3789 * pitch
L_NECK = 1.6667 * Dt
R_BODY = D / 2.0
R_TIP = Dt / 2.0
R_CORE = Dc / 2.0
W_RIDGE = pitch - gap
HALF = math.radians(alpha / 2.0)
L_CONE = (R_BODY - R_TIP) / math.tan(HALF)
BETA = math.radians(beta)

Z_FLARE = (R_TIP - R_CORE) * math.tan(BETA)
Z_RIDGE0 = Z_FLARE + gap
Z_LAST_END = Z_RIDGE0 + N_RIDGE * pitch - gap
Z_HEAD_TOP = Z_LAST_END + L_REF
Z_NECK_TOP = Z_HEAD_TOP + L_NECK
Z1 = Z_NECK_TOP + L_CONE
Z_FILLET_C = Z1 + Rb * (1.0 - math.cos(HALF)) / math.sin(HALF)
L_TOTAL = Z_FILLET_C + Lb

COTB = 1.0 / math.tan(BETA)
SINB = math.sin(BETA)
RHO_FACE = R_TIP - COTB * Rr - Rr / SINB
PT_FLARE_T = (RHO_FACE + Rr * SINB, Rr + Rr * math.cos(BETA))
PT_CONE_T = (R_BODY - Rb * (1.0 - math.cos(HALF)), Z_FILLET_C - Rb * math.sin(HALF))


def arc_pts(cx, cz, r, a0, a1, k=5):
    return [
        (
            cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / float(k))),
            cz + r * math.sin(math.radians(a0 + (a1 - a0) * i / float(k))),
        )
        for i in range(k + 1)
    ]


pts = []
pts += arc_pts(RHO_FACE, Rr, Rr, -90.0, 90.0 - beta, 5)
pts.append((R_CORE, Z_FLARE))
pts.append((R_CORE, Z_RIDGE0))
for i in range(N_RIDGE):
    zs = Z_RIDGE0 + i * pitch
    pts.append((R_TIP, zs + W_RIDGE / 2.0))
    pts.append((R_CORE, zs + W_RIDGE))
    if i < N_RIDGE - 1:
        pts.append((R_CORE, zs + pitch))
pts.append((R_CORE, Z_HEAD_TOP))
pts.append((R_TIP, Z_HEAD_TOP))
pts.append((R_TIP, Z_NECK_TOP))
pts.append(PT_CONE_T)
pts += arc_pts(R_BODY - Rb, Z_FILLET_C, Rb, -alpha / 2.0, 0.0, 5)[1:]
pts.append((R_BODY, L_TOTAL - cham))
pts.append((R_BODY - cham, L_TOTAL))
pts += [(-x, z) for (x, z) in reversed(pts)]

front = d.view("front")
front.polygon(pts, name="prof")
front.centerline((0.0, -0.3 * D), (0.0, L_TOTAL + 0.4 * D))
arc_blend = front.arc((R_BODY - Rb, Z_FILLET_C), Rb, -alpha / 2.0, 0.0, name="blend")

front.dim.dia(
    "dia_body",
    (-R_BODY, Z_FILLET_C + 0.75 * Lb),
    (R_BODY, Z_FILLET_C + 0.75 * Lb),
    value=P.D,
    tol="0/-0.02",
)
front.dim.dia(
    "dia_tip",
    (-R_TIP, (Z_HEAD_TOP + Z_NECK_TOP) / 2.0),
    (R_TIP, (Z_HEAD_TOP + Z_NECK_TOP) / 2.0),
    value=P.Dt,
)
front.dim.linear(
    "len_body", (0.0, L_TOTAL), (0.0, Z_FILLET_C), dir="v", value=P.Lb, tol="+1/0", side="left"
)
front.dim.linear("ref_stack", (0.0, Z_FILLET_C), (0.0, 0.0), dir="v", reference=True, side="left")
chamfer_dim = front.dim.chamfer("chamfer", "E.front.prof.35")
chamfer_dim.set(value=P.c)
front.dim.angle("cone_angle", "E.front.prof.28", "E.front.prof.44", value=P.alpha)
front.dim.rad("r_blend", circle=arc_blend, value=P.Rb, at=135)

front.dim.dia(
    "dt_core",
    (-R_CORE, Z_LAST_END + L_REF / 2.0),
    (R_CORE, Z_LAST_END + L_REF / 2.0),
    value=P.Dc,
    tol="0/-0.2",
    side="bottom",
)
front.dim.linear(
    "dt_pitch",
    (R_TIP, Z_RIDGE0 + W_RIDGE / 2.0),
    (R_TIP, Z_RIDGE0 + pitch + W_RIDGE / 2.0),
    dir="v",
    value=P.p,
    tol="±0.001",
    side="right",
    row=2,
)
front.dim.linear(
    "dt_gap",
    (R_CORE, Z_RIDGE0 + W_RIDGE),
    (R_CORE, Z_RIDGE0 + pitch),
    dir="v",
    value=P.g,
    tol="±0.001",
    side="right",
    row=1,
)

d.notes.tech(
    [
        f"底部锥面切点直径 {2.0 * PT_FLARE_T[0]:.3f}，交点直径 {Dt:g}；",
        f"磨头段 {N_RIDGE} 环均布，环顶与 Φ{Dt:g} 颈部同径；",
        f"磨粒底部锥角 {beta:g}°±0.2°，磨粒圆角 R{Rr:g}±0.01，端部倒角 C{cham:g}。",
    ]
)
d.table(
    "ghparams",
    [
        ["beta", "磨粒底部锥角", P.beta],
        ["Rr", "磨粒圆角", P.Rr],
        ["c", "端部倒角", P.c],
    ],
    headers=["参数", "含义", "数值"],
    title="主要参数",
)
d.general_tol("m")
d.rough_default(6.3)
d.title(name="电镀刀具", drawing_no="YH-0035", material="通用材质", scale="2:1")
'''


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("LCAD_TEMPLATES", str(tmp_path / "user-templates"))
    monkeypatch.delenv("LCAD_PROJECT_ROOT", raising=False)


def _cli(*args, cwd=None, env=None):
    merged = dict(os.environ)
    merged["PYTHONIOENCODING"] = "utf-8"
    merged.setdefault("LCAD_NO_VIEW", "1")
    if env:
        merged.update(env)
    r = subprocess.run(
        [sys.executable, "-m", "linercad", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=merged,
        cwd=cwd,
    )
    try:
        return r.returncode, json.loads(r.stdout)
    except json.JSONDecodeError as e:
        raise AssertionError(f"rc={r.returncode} stdout={r.stdout!r} stderr={r.stderr!r}") from e


def _make_drawing(path: Path, src: str) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    (path / "drawing.py").write_text(src, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=path, check=True)
    subprocess.run(["git", "add", "drawing.py"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "e0 · init"], cwd=path, check=True)
    return path


def _stop_viewer(drawing_dir: Path):
    state = drawing_dir / ".linercad" / "viewer.json"
    if not state.is_file():
        return
    try:
        pid = json.loads(state.read_text(encoding="utf-8"))["pid"]
    except (OSError, ValueError, KeyError):
        return
    if viewer._pid_alive(pid):
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
        else:
            os.kill(pid, 9)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and viewer._pid_alive(pid):
        time.sleep(0.1)


def test_init_set_relaxes_bounds_by_default_and_strict_bounds_rejects(tmp_path):
    src = (
        "from linercad import Drawing, Param\n"
        'd = Drawing(sheet="A3", std="GB", scale="1:1")\n'
        "P = d.params(\n"
        '    L=Param(100, min=80, max=150, label="总长"),\n'
        '    H=Param(50, min=30, max=80, label="高度"),\n'
        '    D=Param(25, min=15, max=28, label="孔径", rule="D < H"),\n'
        ")\n"
        'front = d.view("front")\n'
        'front.rect((0, 0), P.L, P.H, name="body")\n'
        'front.circle((P.L / 2, P.H / 2), P.D / 2, name="hole")\n'
        'front.dim.linear("L", (0, 0), (P.L, 0), value=P.L)\n'
        'front.dim.linear("H", (0, 0), (0, P.H), value=P.H)\n'
        'front.dim.dia("D", circle="E.front.hole.1", value=P.D)\n'
        'd.title(name="软范围试件", drawing_no="SB-01")\n'
    )
    d_src = _make_drawing(tmp_path / "src", src)
    assert commands.save_template(d_src, "soft-tpl")["ok"]

    # Out-of-range --set relaxes min/max automatically while preserving rule checks
    inst = tmp_path / "inst-relaxed"
    code, out = _cli(
        "init",
        str(inst),
        "--from",
        "soft-tpl",
        "--set",
        "L=50",
        "H=25",
        "D=10",
    )
    assert code == 0 and out["ok"] and out["errors"] == 0, out
    relaxed = {r["name"]: r for r in out["relaxed_bounds"]}
    assert set(relaxed) == {"L", "H", "D"}
    assert relaxed["L"]["old_min"] == 80 and relaxed["L"]["new_min"] == 50
    assert relaxed["D"]["old_min"] == 15 and relaxed["D"]["new_min"] == 10

    ctx = commands.context(inst)
    by_name = {p["name"]: p for p in ctx["params"]}
    assert by_name["L"]["value"] == 50 and by_name["L"]["min"] == 50
    assert by_name["H"]["value"] == 25 and by_name["H"]["min"] == 25
    assert by_name["D"]["value"] == 10 and by_name["D"]["min"] == 10

    # --strict-bounds restores strict rejection & full rollback
    strict_dir = tmp_path / "inst-strict"
    code_s, out_s = _cli(
        "init",
        str(strict_dir),
        "--from",
        "soft-tpl",
        "--set",
        "L=50",
        "--strict-bounds",
    )
    assert code_s == 1 and not out_s["ok"] and out_s["rolled_back"] is True
    assert out_s["error"]["code"] == "param"
    assert not strict_dir.exists()

    # Hard Param.rule (D < H) is NEVER relaxed and must reject + roll back
    rule_dir = tmp_path / "inst-rule-fail"
    code_r, out_r = _cli(
        "init",
        str(rule_dir),
        "--from",
        "soft-tpl",
        "--set",
        "D=95",
        "H=90",
    )
    assert code_r == 1 and not out_r["ok"] and out_r["rolled_back"] is True
    assert out_r["error"]["code"] == "param" and "D < H" in out_r["error"]["message"]
    assert not rule_dir.exists()


def test_init_scale_scales_length_params_skips_deg_and_combines_with_set(tmp_path):
    src = (
        "from linercad import Drawing, Param\n"
        'd = Drawing(sheet="A3", std="GB", scale="1:1")\n'
        "P = d.params(\n"
        '    L=Param(100, min=40, max=200, step=2, unit="mm", label="长度"),\n'
        '    H=Param(60, min=20, max=120, unit="mm", label="高度"),\n'
        '    ang=Param(75, min=60, max=85, unit="deg", label="锥角"),\n'
        '    n=Param(4, min=2, max=8, unit="", label="计数"),\n'
        ")\n"
        'front = d.view("front")\n'
        'front.rect((0, 0), P.L, P.H, name="body")\n'
        'front.dim.linear("L", (0, 0), (P.L, 0), value=P.L)\n'
        'front.dim.linear("H", (0, 0), (0, P.H), value=P.H)\n'
        'd.notes.tech([f"锥角 {float(P.ang):g}°", f"数量 {int(float(P.n))}"])\n'
        'd.title(name="缩放试件", drawing_no="SC-01")\n'
    )
    d_src = _make_drawing(tmp_path / "src", src)
    assert commands.save_template(d_src, "scale-tpl")["ok"]

    inst = tmp_path / "scaled"
    code, out = _cli(
        "init",
        str(inst),
        "--from",
        "scale-tpl",
        "--scale",
        "0.5",
        "--set",
        "H=35",
    )
    assert code == 0 and out["ok"] and out["errors"] == 0, out
    assert out["scale"] == 0.5
    scaled_names = {r["name"]: r for r in out["scaled_params"]}
    assert set(scaled_names) == {"L", "H"}  # deg and "" are NOT scaled
    assert scaled_names["L"]["new_value"] == 50

    ctx = commands.context(inst)
    by_name = {p["name"]: p for p in ctx["params"]}
    assert by_name["L"]["value"] == 50 and by_name["L"]["min"] == 20 and by_name["L"]["max"] == 100
    assert by_name["L"]["step"] == 1
    assert by_name["H"]["value"] == 35  # --set overrides --scale
    assert by_name["ang"]["value"] == 75
    assert by_name["n"]["value"] == 4

    # Error guards on --scale
    c_no_from, o_no_from = _cli("init", str(tmp_path / "bad1"), "--scale", "0.5")
    assert c_no_from == 1 and not o_no_from["ok"]
    c_zero, o_zero = _cli("init", str(tmp_path / "bad2"), "--from", "scale-tpl", "--scale", "0")
    assert c_zero == 1 and not o_zero["ok"]


def test_template_save_rejects_hardcoded_literals_and_detects_layout_regressions(tmp_path):
    hardcoded_src = (
        "from linercad import Drawing, Param\n"
        'd = Drawing(sheet="A3", std="GB", scale="1:1")\n'
        "P = d.params(\n"
        '    L=Param(100, min=40, max=200, unit="mm", label="总长"),\n'
        '    H=Param(50, min=20, max=100, unit="mm", label="高度"),\n'
        '    Rr=Param(0.07, min=0.04, max=0.1, unit="mm", label="圆角"),\n'
        '    c=Param(0.6, min=0.3, max=1.2, unit="mm", label="倒角"),\n'
        ")\n"
        'front = d.view("front")\n'
        'front.rect((0, 0), P.L, P.H, name="body")\n'
        'front.dim.linear("L", (0, 0), (P.L, 0), value=P.L)\n'
        'front.dim.linear("H", (0, 0), (0, P.H), value=P.H)\n'
        'front.note("rr", "R0.07±0.01", anchor=(20, 10))\n'
        'd.notes.tech(["端部倒角 C0.6。"])\n'
        'd.table("ptbl", [["Rr", P.Rr], ["c", P.c]], headers=["参", "值"])\n'
        'd.title(name="硬编码试件", drawing_no="HC-01")\n'
    )
    bad_dir = _make_drawing(tmp_path / "hardcoded", hardcoded_src)

    # Default save MUST reject due to hardcoded R0.07 & C0.6
    code, out = _cli("-C", str(bad_dir), "template", "save", "bad-hc")
    assert code == 1 and not out["ok"], out
    leaks = out["error"]["values"]["probe"]["literal_leaks"]
    leaked_params = {x["param"] for x in leaks}
    assert {"Rr", "c"} <= leaked_params, leaks
    assert not (Path(os.environ["LCAD_TEMPLATES"]) / "bad-hc").exists()

    # --force-probe-fail saves with literal_leaks recorded in warning & manifest
    code_f, out_f = _cli(
        "-C", str(bad_dir), "template", "save", "bad-hc-forced", "--force-probe-fail"
    )
    assert code_f == 0 and out_f["ok"] and "literal_leaks=" in out_f["warning"]
    assert len(out_f["template"]["probe"]["literal_leaks"]) >= 2

    # Fix with f-strings -> probe passes cleanly with scale_probes
    clean_src = hardcoded_src.replace('"R0.07±0.01"', 'f"R{float(P.Rr):g}±0.01"').replace(
        '"端部倒角 C0.6。"', 'f"端部倒角 C{float(P.c):g}。"'
    )
    good_dir = _make_drawing(tmp_path / "clean", clean_src)
    code_g, out_g = _cli("-C", str(good_dir), "template", "save", "good-tpl")
    assert code_g == 0 and out_g["ok"], out_g
    probe = out_g["template"]["probe"]
    assert probe["literal_leaks"] == []
    assert [sp["factor"] for sp in probe["scale_probes"]] == [0.75, 1.25]
    assert all(sp["ok"] for sp in probe["scale_probes"]), probe["scale_probes"]
    assert out_g["template"]["lcad_version"] == linercad.__version__

    # Scaling/bounds that introduce a new layout warning are surfaced in layout_regressions
    lay_src = (
        "from linercad import Drawing, Param\n"
        'd = Drawing(sheet="A4", std="GB", scale="1:1")\n'
        'P = d.params(L=Param(120, min=80, max=250, label="总长"), H=Param(80, min=40, max=160, label="高度"))\n'
        'front = d.view("front")\n'
        'front.rect((0, 0), P.L, P.H, name="body")\n'
        'front.dim.linear("L", (0, 0), (P.L, 0), value=P.L)\n'
        'front.dim.linear("H", (0, 0), (0, P.H), value=P.H)\n'
        'd.title(name="布局回归试件", drawing_no="LR-01")\n'
    )
    lay_dir = _make_drawing(tmp_path / "lay-reg", lay_src)
    code_lr, out_lr = _cli("-C", str(lay_dir), "template", "save", "lay-reg-tpl")
    assert code_lr == 0 and out_lr["ok"], out_lr
    assert out_lr["template"]["probe"]["layout_regressions"], out_lr["template"]["probe"]
    assert "新增布局告警" in out_lr.get("warning", ""), out_lr


def test_init_one_shot_png_ensure_viewer_export_and_rollback(tmp_path):
    src = (
        "from linercad import Drawing, Param\n"
        'd = Drawing(sheet="A3", std="GB", scale="1:1")\n'
        'P = d.params(L=Param(100, min=40, max=200, label="总长"), H=Param(50, min=20, max=100, label="高度"))\n'
        'front = d.view("front")\n'
        'front.rect((0, 0), P.L, P.H, name="body")\n'
        'front.dim.linear("L", (0, 0), (P.L, 0), value=P.L)\n'
        'front.dim.linear("H", (0, 0), (0, P.H), value=P.H)\n'
        'd.title(name="直通试件", drawing_no="OS-01")\n'
    )
    d_src = _make_drawing(tmp_path / "src", src)
    assert commands.save_template(d_src, "oneshot-tpl")["ok"]

    # Mutual exclusion: --ensure-viewer + --no-viewer -> exit 2
    inst_bad = tmp_path / "bad-flags"
    c_ex, o_ex = _cli(
        "init",
        str(inst_bad),
        "--from",
        "oneshot-tpl",
        "--ensure-viewer",
        "--no-viewer",
    )
    assert c_ex == 2 and o_ex["error"]["code"] == "usage" and not inst_bad.exists()

    # One-shot: --scale 0.5 --png --ensure-viewer --export <dir>
    inst = tmp_path / "oneshot-inst"
    exp_dir = tmp_path / "oneshot-export"
    try:
        code, out = _cli(
            "init",
            str(inst),
            "--from",
            "oneshot-tpl",
            "--scale",
            "0.5",
            "--png",
            "--ensure-viewer",
            "--export",
            str(exp_dir),
            "--formats",
            "dxf,pdf",
        )
        assert code == 0 and out["ok"] and out["errors"] == 0, out
        assert out["lcad_version"] == linercad.__version__
        png_p = Path(out["png"])
        assert png_p.is_file() and png_p.read_bytes()[:8] == PNG_MAGIC
        w, h = struct.unpack(">II", png_p.read_bytes()[16:24])
        assert w > 0 and h > 0
        assert out["viewer"]["url"].startswith("http://127.0.0.1:")
        assert out["viewer"]["opened"] is False
        assert out["export"]["tag"] == "rev-A"
        assert (exp_dir / "drawing.dxf").is_file()
        assert (exp_dir / "drawing.pdf").is_file()
    finally:
        _stop_viewer(inst)

    # Export failure (--formats bad) fails upfront without creating dir
    bad_fmt_dir = tmp_path / "bad-fmt"
    c_bf, o_bf = _cli(
        "init",
        str(bad_fmt_dir),
        "--from",
        "oneshot-tpl",
        "--export",
        str(tmp_path / "exp2"),
        "--formats",
        "svg",
    )
    assert c_bf == 1 and not o_bf["ok"] and not bad_fmt_dir.exists()


def test_lcad_version_field_on_commands_and_errors(tmp_path):
    ver = linercad.__version__
    c_v, o_v = _cli("--version")
    assert c_v == 0 and o_v == {"ok": True, "version": ver}

    d_dir = tmp_path / "vdraw"
    c_i, o_i = _cli("init", str(d_dir))
    assert c_i == 0 and o_i["lcad_version"] == ver

    for cmd in ("check", "render", "log", "context"):
        c, o = _cli("-C", str(d_dir), cmd)
        assert c == 0 and o["lcad_version"] == ver, (cmd, o)

    c_l, o_l = _cli("-C", str(d_dir), "template", "list")
    assert c_l == 0 and o_l["lcad_version"] == ver

    c_err, o_err = _cli("-C", str(d_dir), "context", "NO.SUCH.ID")
    assert c_err == 1 and not o_err["ok"] and o_err["lcad_version"] == ver


def test_grinding_head_11_params_no_skip_and_half_scale_one_shot(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    src_dir = _make_drawing(proj / "gh-v2-src", GRINDING_HEAD_TEMPLATE_SRC)

    code, saved = _cli(
        "-C",
        str(src_dir),
        "template",
        "save",
        "gh-tool-v2",
        "--scope",
        "project",
        "--project",
        str(proj),
        "--tag",
        "r2",
    )
    assert code == 0 and saved["ok"], saved
    probe = saved["template"]["probe"]
    assert probe["builds"] == 22  # 11 params * 2 bounds -> nothing skipped!
    assert probe["skipped"] == []
    assert probe["failed"] == []
    assert probe["literal_leaks"] == []
    assert all(sp["ok"] for sp in probe["scale_probes"]), probe["scale_probes"]

    inst_dir = proj / "gh-half"
    exp_dir = proj / "gh-half-export"
    t0 = time.monotonic()
    code_i, out_i = _cli(
        "-C",
        str(proj),
        "init",
        str(inst_dir),
        "--from",
        "gh-tool-v2",
        "--scale",
        "0.5",
        "--png",
        "--export",
        str(exp_dir),
    )
    elapsed = time.monotonic() - t0
    assert code_i == 0 and out_i["ok"] and out_i["errors"] == 0, out_i
    assert out_i["warnings"] == [], out_i["warnings"]
    assert elapsed < 30.0
    assert Path(out_i["png"]).is_file()
    assert (exp_dir / "drawing.dxf").is_file() and (exp_dir / "drawing.pdf").is_file()

    dxf_txt = (exp_dir / "drawing.dxf").read_text(encoding="utf-8", errors="replace")
    for expected in ("0.843", "0.9", "R0.035±0.01", "C0.3", "61.3°±0.2°", "0.475", "0.095"):
        assert expected in dxf_txt, expected
    for stale in ("R0.07", "C0.6", "1.687"):
        assert stale not in dxf_txt, stale
