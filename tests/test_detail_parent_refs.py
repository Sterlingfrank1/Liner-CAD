"""Regression tests for v0.1.4-RC ergonomics:
1. Detail views directly referencing parent-view edges, arcs, features, anchors, and PMI targets.
2. View.polyline(..., closed=True).
3. DimNS.chamfer(..., value=...).
4. Drawing.__getitem__ / resolve_point helpful hint when accessing 0-based edge ID ``E.<v>.<f>.0``.
"""

from __future__ import annotations

import math

import pytest

from linercad import Drawing, Param, checks, dxfout
from linercad.errors import InvalidArgument, NotFound
from linercad.geometry import resolve_point
from linercad.layout import Line, layout


def _make_detail_drawing():
    d = Drawing(sheet="A3")
    d.title(name="局部放大测试件", drawing_no="DET-001")
    f = d.view("front")
    # Main body + bevel + fillet arc + hole + closed patch inside detail circle around (20, 10)
    f.line((10, 10), (22, 10), name="a")
    f.line((22, 10), (24, 12), name="bev")
    f.line((22, 10), (22, 18), name="b")
    f.arc((20, 12), 2.5, 0, 90, name="fillet")
    f.circle((17, 13), 1.5, name="hole")
    f.polyline([(15, 7), (19, 7), (19, 9), (15, 9)], name="patch", closed=True)
    # Unrelated view
    t = d.view("top")
    t.line((0, 0), (20, 0), name="tline")
    t.line((0, 0), (2, 2), name="tbev")
    t.arc((10, 5), 2.0, 0, 90, name="tarc")
    t.rect((0, 0), 10, 5, name="tbox")
    det = d.detail("I", parent="front", center=(20, 11), r=6, scale="4:1")
    return d, f, t, det


def test_detail_direct_parent_dims_anchors_chamfer_and_hatch():
    d, f, _t, det = _make_detail_drawing()

    ang = det.dim.angle("ang", "E.front.a.1", "E.front.b.1")
    rad = det.dim.rad("r1", circle="E.front.fillet.1")
    dia = det.dim.dia("d1", circle="E.front.hole.1")
    lin = det.dim.linear("len1", "E.front.a.1:start", "E.front.a.1:end", dir="h")
    lin_ref = det.dim.linear("len2", ref="E.front.b.1")
    aln = det.dim.aligned("al1", "E.front.bev.1:start", "E.front.bev.1:end")
    ch = det.dim.chamfer("ch1", "E.front.bev.1")
    note = det.note("n1", "tip", anchor="E.front.a.1:end")
    ht = det.hatch("h1", loops=["F.front.patch"])

    # Measured values must remain true parent model sizes (not scaled by 4:1)
    assert ang.value == pytest.approx(90.0, abs=1e-6)
    assert rad.value == pytest.approx(2.5, abs=1e-6)
    assert dia.value == pytest.approx(3.0, abs=1e-6)
    assert lin.value == pytest.approx(12.0, abs=1e-6)
    assert lin_ref.value == pytest.approx(8.0, abs=1e-6)
    assert aln.value == pytest.approx(math.hypot(2.0, 2.0), abs=1e-6)
    assert ch.value == pytest.approx(2.0, abs=1e-6)
    assert ch.text == "C2"

    layout(d)

    # Verify detail annotations sit near the detail view (scaled by det.scale=4), not front view
    det_center = det.to_sheet(20, 11)
    front_center = f.to_sheet(20, 11)
    assert math.dist(det_center, front_center) > 20.0

    for el in (ang, rad, dia, lin, lin_ref, aln, ch, note, ht):
        assert el._prims, f"{el.id} has no layout prims"
        b = el.bbox
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        assert math.dist((cx, cy), det_center) < math.dist((cx, cy), front_center), el.id

    # Verify chamfer anchor lands exactly on scaled parent midpoint in detail view
    expected_bev_mid = det.to_sheet(23.0, 11.0)
    ch_lines = [p for p in ch._prims if isinstance(p, Line)]
    assert any(
        min(math.dist(ln.p, expected_bev_mid), math.dist(ln.q, expected_bev_mid)) < 1e-4
        for ln in ch_lines
    )

    # Checks and DXF export succeed without errors
    findings = checks.run(d)
    errors = [x for x in findings if x.get("severity") == "error"]
    assert not errors, errors
    doc, _idx, failures = dxfout.to_doc(d)
    assert not failures and len(list(doc.modelspace())) > 0


def test_detail_direct_parent_pmi_lands_on_detail_geometry():
    d = Drawing(sheet="A3")
    d.title(name="细节PMI件", drawing_no="DET-002")
    f = d.view("front")
    f.turned("body", [(0, 10), (30, 10), (30, 15), (90, 15)])
    # Fit dim on parent view
    f_dim = f.dim.dia("d_fit", (0, 10), (0, -10), tol="h7")
    det = d.detail("I", parent="front", center=(30, 10), r=5, scale="4:1")
    # Fit dim on detail view referencing parent anchors
    det.dim.linear("det_fit", (25, 10), (30, 10), tol="h7")

    # PMI on detail referencing parent edge, parent feature, and parent dim
    dt_edge = det.datum("A", ref="E.front.body.1")
    dt_dim = det.datum("B", ref=f_dim)
    gt = det.gtol("run", "circular_runout", 0.02, datums=["A"], ref="E.front.body.1")
    rg_edge = det.rough("ra1", 0.8, ref="E.front.body.1")
    rg_feat = det.rough("ra2", 1.6, ref="F.front.body")
    d.rough_default(6.3)

    layout(d)

    det_center = det.to_sheet(30, 10)
    # E.front.body.1 runs from (0,10) to (30,10), clipped inside (30,10,r=5) to (25,10)..(30,10).
    # PMI tips anchored on E.front.body.1 must land on the drawn clipped detail geometry!
    for el in (dt_edge, gt, rg_edge, rg_feat):
        assert el._prims, f"{el.id} has no prims"
        b = el.bbox
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        assert math.dist((cx, cy), det_center) < 60.0, (el.id, b, det_center)

    # Parent dim datum scaled by det.scale / front.scale -> non-empty prims placed in detail view
    assert dt_dim._prims
    # rough_fit should accept roughness on parent edge for fit dim in detail view
    findings = checks.run(d)
    errors = [x for x in findings if x.get("severity") == "error"]
    assert not errors, errors
    rough_fit_ids = [x["id"] for x in findings if x["rule"] == "rough_fit"]
    assert "D.det_fit" not in rough_fit_ids

    doc, _idx, failures = dxfout.to_doc(d)
    assert not failures and len(list(doc.modelspace())) > 0


def test_detail_rejects_unrelated_view_references():
    _d, _f, _t, det = _make_detail_drawing()

    with pytest.raises(InvalidArgument, match="视图 top"):
        det.dim.linear("bad1", "E.top.tline.1:start", "E.top.tline.1:end")
    with pytest.raises(InvalidArgument, match="视图 top"):
        det.dim.linear("bad1b", ref="E.top.tline.1")
    with pytest.raises(InvalidArgument, match="视图 top"):
        det.dim.angle("bad2", "E.top.tline.1", "E.front.a.1")
    with pytest.raises(InvalidArgument, match="视图 top"):
        det.dim.rad("bad3", circle="E.top.tarc.1")
    with pytest.raises(InvalidArgument, match="视图 top"):
        det.dim.chamfer("bad4", "E.top.tbev.1")
    with pytest.raises(InvalidArgument, match="视图 top"):
        det.hatch("bad5", loops=["F.top.tbox"])
    with pytest.raises(InvalidArgument, match="视图 top"):
        det.datum("Z", ref="E.top.tline.1")
    with pytest.raises(InvalidArgument, match="视图 top"):
        det.gtol("bad6", "flatness", 0.01, ref="E.top.tline.1")
    with pytest.raises(InvalidArgument, match="视图 top"):
        det.rough("bad7", 1.6, ref="E.top.tline.1")


def test_polyline_closed_option():
    d = Drawing(sheet="A3")
    d.title(name="多段线闭合测试", drawing_no="PL-001")
    f = d.view("front")

    open_f = f.polyline([(0, 0), (10, 0), (10, 5)], name="open_p")
    assert open_f.closed is False
    assert len(open_f.edges) == 2
    assert open_f.loop() is None

    closed_f = f.polyline([(0, 0), (20, 0), (20, 10), (0, 10)], name="closed_p", closed=True)
    assert closed_f.closed is True
    assert len(closed_f.edges) == 4
    assert closed_f.loop() == [(0.0, 0.0), (20.0, 0.0), (20.0, 10.0), (0.0, 10.0)]

    # Duplicate closing point does not create a zero-length 4th segment on a triangle
    tri = f.polyline([(30, 0), (40, 0), (35, 8), (30, 0)], name="tri", closed=True)
    assert tri.closed is True and len(tri.edges) == 3

    # Closed polyline works as a hatch boundary
    ht = f.hatch("h_poly", loops=["F.front.closed_p"])
    layout(d)
    assert ht._prims
    doc, _idx, failures = dxfout.to_doc(d)
    assert not failures and len(list(doc.modelspace())) > 0

    with pytest.raises(InvalidArgument, match="至少要 3 个点"):
        f.polyline([(0, 0), (5, 0)], name="too_short", closed=True)


def test_chamfer_optional_value_and_param():
    d = Drawing(sheet="A3")
    P = d.params(c=Param(1.5, label="倒角"))
    f = d.view("front")
    f.line((0, 10), (2, 12), name="bev1")
    f.line((10, 10), (12, 12), name="bev2")
    f.line((20, 10), (22, 12), name="bev3")

    ch_default = f.dim.chamfer("c1", "E.front.bev1.1")
    assert ch_default.value == pytest.approx(2.0)
    assert ch_default.text == "C2"

    ch_num = f.dim.chamfer("c2", "E.front.bev2.1", value=0.5)
    assert ch_num.value == pytest.approx(0.5)
    assert ch_num.text == "C0.5"

    ch_param = f.dim.chamfer("c3", "E.front.bev3.1", value=P.c)
    assert ch_param.value == pytest.approx(1.5)
    assert ch_param.text == "C1.5"
    assert ch_param.covers == ["c"]


def test_edge_zero_index_not_found_hint_and_candidates():
    d = Drawing(sheet="A3")
    f = d.view("front")
    f.rect((0, 0), 40, 20, name="box")

    # Direct lookup d["E.front.box.0"]
    with pytest.raises(NotFound) as ei:
        _ = d["E.front.box.0"]
    assert "边索引从 .1 开始" in (ei.value.hint or "")
    assert ei.value.candidates[0] == "E.front.box.1"

    # Direct lookup with anchor suffix d["E.front.box.0:start"]
    with pytest.raises(NotFound) as ei2:
        _ = d["E.front.box.0:start"]
    assert "边索引从 .1 开始" in (ei2.value.hint or "")
    assert ei2.value.candidates[0] == "E.front.box.1"

    # resolve_point and API call
    with pytest.raises(NotFound) as ei3:
        resolve_point(d, "E.front.box.0:start", view="front")
    assert "边索引从 .1 开始" in (ei3.value.hint or "")
    assert ei3.value.candidates[0] == "E.front.box.1"

    with pytest.raises(NotFound) as ei4:
        f.dim.linear("bad", "E.front.box.0:start", "E.front.box.1:end")
    assert "边索引从 .1 开始" in (ei4.value.hint or "")
    assert ei4.value.candidates[0] == "E.front.box.1"

    # Non-existent feature still raises normal NotFound without misleading .1 hint
    with pytest.raises(NotFound) as ei5:
        _ = d["E.front.nonexistent.0"]
    assert "边索引从 .1 开始" not in (ei5.value.hint or "")
