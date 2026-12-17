"""Views and 2D native geometry (SPEC §4.2). Coordinates are view-local model mm."""

from __future__ import annotations

import math

from .errors import InvalidArgument
from .model import ROLES, Element, check_name, num
from .record import mutator

EPS = 1e-9


def _role(role):
    if role not in ROLES:
        raise InvalidArgument(
            f"线型角色 {role!r} 不存在", candidates=list(ROLES), values={"role": role}
        )
    return role


def view_allows(d, view, el_view) -> bool:
    """True when ``view`` may reference an element belonging to ``el_view``.

    A detail view may directly reference elements/anchors of its immediate parent view.
    """
    if el_view == view:
        return True
    v = d.get(f"V.{view}")
    return v is not None and v.aux == "detail" and v._intent.get("parent") == el_view


def resolve_point(d, p, view=None, what="点"):
    """``(x, y)`` (numbers or expressions) or an anchor ``"<ID>:<anchor>"`` → (x, y)."""
    if isinstance(p, str):
        if ":" not in p:
            raise InvalidArgument(
                f"{what} {p!r} 不是锚点；锚点写成 '<元素ID>:<start|end|mid|center>'",
                values={what: p},
            )
        eid, anchor = p.rsplit(":", 1)
        el = d[eid]
        if view is not None and el.view is not None and not view_allows(d, view, el.view):
            raise InvalidArgument(
                f"锚点 {p} 在视图 {el.view}，不在 {view}", id=eid, values={"view": el.view}
            )
        pts = el._anchors() if hasattr(type(el), "_anchors") else {}
        if anchor not in pts or pts[anchor] is None:
            raise InvalidArgument(
                f"{eid} 没有锚点 {anchor!r}",
                id=eid,
                candidates=[k for k, v in pts.items() if v is not None],
            )
        return pts[anchor]
    try:
        x, y = p
    except (TypeError, ValueError):
        raise InvalidArgument(f"{what} 应为 (x, y) 或锚点串，收到 {p!r}", values={what: repr(p)})
    return (num(x, f"{what}.x"), num(y, f"{what}.y"))


def _pt(p):
    return [p[0], p[1]]


class Edge(Element):
    """A single geometric primitive: line, circle or arc."""

    kind = "edge"
    SETTABLE = ("role",)
    READ = ("shape", "role", "length", "dir", "start", "end", "mid", "center", "r", "feature")

    shape = property(lambda s: s._intent["shape"])
    role = property(lambda s: s._intent["role"])
    feature = property(lambda s: s._intent.get("feature"))

    @property
    def r(self):
        return self._intent.get("r")

    @property
    def center(self):
        c = self._intent.get("c")
        return tuple(c) if c else None

    def _arc_pt(self, a):
        cx, cy = self._intent["c"]
        r = self._intent["r"]
        return (cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a)))

    def _sweep(self):
        a0, a1 = self._intent["start"], self._intent["end"]
        return (a1 - a0) % 360 or 360

    @property
    def start(self):
        s = self.shape
        if s == "line":
            return tuple(self._intent["p1"])
        if s == "arc":
            return self._arc_pt(self._intent["start"])
        return None

    @property
    def end(self):
        s = self.shape
        if s == "line":
            return tuple(self._intent["p2"])
        if s == "arc":
            return self._arc_pt(self._intent["end"])
        return None

    @property
    def mid(self):
        s = self.shape
        if s == "line":
            (x1, y1), (x2, y2) = self._intent["p1"], self._intent["p2"]
            return ((x1 + x2) / 2, (y1 + y2) / 2)
        if s == "arc":
            return self._arc_pt(self._intent["start"] + self._sweep() / 2)
        return tuple(self._intent["c"])

    @property
    def length(self):
        s = self.shape
        if s == "line":
            (x1, y1), (x2, y2) = self._intent["p1"], self._intent["p2"]
            return math.hypot(x2 - x1, y2 - y1)
        if s == "circle":
            return 2 * math.pi * self._intent["r"]
        return math.radians(self._sweep()) * self._intent["r"]

    @property
    def dir(self):
        if self.shape != "line":
            return None
        (x1, y1), (x2, y2) = self._intent["p1"], self._intent["p2"]
        if abs(y2 - y1) < EPS:
            return "h"
        if abs(x2 - x1) < EPS:
            return "v"
        return None

    def _anchors(self):
        return {"start": self.start, "end": self.end, "mid": self.mid, "center": self.center}

    def _apply_set(self, fields):
        if "role" in fields:
            _role(fields["role"])
        self._intent.update(fields)

    def _apply_move(self, dx, dy):
        i = self._intent
        for k in ("p1", "p2", "c"):
            if k in i:
                i[k] = [i[k][0] + dx, i[k][1] + dy]


class Feature(Element):
    """A named group of edges (and its centre lines)."""

    kind = "feature"
    READ = ("type", "edges", "closed")

    type = property(lambda s: s._intent["type"])
    closed = property(lambda s: bool(s._intent.get("closed")))

    @property
    def edges(self):
        return [self._d._els[i] for i in self._intent["edges"] if i in self._d._els]

    def _children(self):
        i = self._intent
        out = list(i["edges"]) + list(i.get("centers", []))
        if i.get("hatch"):
            out.append(i["hatch"])
        return out + [f"F.{i['view']}.{g}" for g in i.get("grooves", [])]

    def loop(self):
        """Closed boundary as a point list (polygon/rect) or ('circle', c, r)."""
        i = self._intent
        if not i.get("closed"):
            return None
        if i["type"] == "circle":
            return ("circle", tuple(i["c"]), i["r"])
        return [tuple(p) for p in i["points"]]

    def _apply_move(self, dx, dy):
        i = self._intent
        if "points" in i:
            i["points"] = [[p[0] + dx, p[1] + dy] for p in i["points"]]
        if "profile" in i:  # turned: (x, r) pairs about the axis
            i["profile"] = [[p[0] + dx, p[1]] for p in i["profile"]]
            i["axis"] = i["axis"] + dy
        if "c" in i:
            i["c"] = [i["c"][0] + dx, i["c"][1] + dy]
        for cid in self._children():
            el = self._d._els.get(cid)
            if el is not None:
                el._apply_move(dx, dy)


class CenterLine(Element):
    """Centre line (thin chain line). Extension beyond the outline is added at layout from the std."""

    kind = "center"
    READ = ("type",)

    type = property(lambda s: s._intent["type"])

    def _anchors(self):
        i = self._intent
        if i["type"] == "line":
            (x1, y1), (x2, y2) = i["p1"], i["p2"]
            return {
                "start": tuple(i["p1"]),
                "end": tuple(i["p2"]),
                "mid": ((x1 + x2) / 2, (y1 + y2) / 2),
            }
        return {"center": tuple(i["c"])}

    def _apply_move(self, dx, dy):
        i = self._intent
        for k in ("p1", "p2", "c"):
            if k in i:
                i[k] = [i[k][0] + dx, i[k][1] + dy]


class View(Element):
    """A basic view. Geometry methods take view-local model coordinates."""

    kind = "view"
    LAYOUT = ("at",)
    READ = ("name", "dim")

    name = property(lambda s: s._intent["name"])

    def _apply_place(self, fields):
        at = fields.get("at")
        if at is not None:
            fields = dict(fields, at=list(resolve_point(self._d, at, what="at")))
        super()._apply_place(fields)

    def _apply_move(self, dx, dy):
        n = self.name
        if (
            self.aux is None
            and (n in ("top", "bottom") and abs(dx) > 1e-9)
            or (n in ("left", "right", "rear") and abs(dy) > 1e-9)
        ):
            free = "dy" if n in ("top", "bottom") else "dx"
            raise InvalidArgument(
                f"{self._id} 只能沿 {free} 方向移动，否则破坏投影对齐",
                id=self._id,
                values={"dx": dx, "dy": dy},
                hint="移动整组视图用 V.front.move(...)",
            )
        ox, oy = self._layout.get("offset", [0.0, 0.0])
        self._layout["offset"] = [ox + dx, oy + dy]

    def _children(self):
        return [
            e._id
            for e in self._d._els.values()
            if e is not self and (e.view == self.name or e._intent.get("target") == self.name)
        ]

    @property
    def scale(self):
        """Sheet mm per model mm for this view (detail views have their own)."""
        return self._intent.get("scale") or self._d.scale

    @property
    def aux(self):
        return self._intent.get("aux")

    # ---- coordinates (after layout) -----------------------------------------------------
    def _origin(self):
        o = self._resolved.get("origin")
        if o is None:
            raise InvalidArgument(f"{self._id} 还没有布局结果，先 lcad build", id=self._id)
        return o

    def to_sheet(self, x, y):
        """View-local model point → sheet coordinates."""
        ox, oy = self._origin()
        s = self.scale
        return (ox + num(x, "x") * s, oy + num(y, "y") * s)

    def to_local(self, x, y):
        """Sheet point → view-local model coordinates."""
        ox, oy = self._origin()
        s = self.scale
        return ((num(x, "x") - ox) / s, (num(y, "y") - oy) / s)

    # ---- annotations (implemented in annotate.py) ----------------------------------------
    @property
    def dim(self):
        from .annotate import DimNS

        return DimNS(self)

    @mutator("note")
    def note(self, name, text, anchor, dir=None, length=None):
        from .annotate import view_note

        return view_note(self, name, text, anchor, dir, length)

    @mutator("project")
    def project(
        self,
        name="model",
        cut=None,
        depth=0.0,
        region=None,
        ribs=(),
        hidden=True,
        model="main",
        half="right",
    ):
        """Project the 3D model into this view → feature ``F.<view>.<name>`` (SPEC M3 §1.1)."""
        from .source3d import view_project

        return view_project(self, name, cut, depth, region, ribs, hidden, model, half)

    @mutator("hatch")
    def hatch(self, name, loops, outline=None):
        from .annotate import view_hatch

        return view_hatch(self, name, loops, outline)

    @mutator("datum")
    def datum(self, letter, ref, at=None, length=None):
        """Datum feature symbol → DT.<letter>; ref = dimension (axis) or edge (surface)."""
        from .pmi import view_datum

        return view_datum(self, letter, ref, at, length)

    @mutator("gtol")
    def gtol(
        self, name, char, value, datums=(), ref=None, zone=None, modifiers=(), at=None, length=None
    ):
        """Geometric tolerance frame → G.<name> (GB/T 1182-2018)."""
        from .pmi import view_gtol

        return view_gtol(self, name, char, value, datums, ref, zone, modifiers, at, length)

    @mutator("rough")
    def rough(
        self, name, value, ref, param="Ra", removal="required", process=None, at=None, length=None
    ):
        """Surface texture symbol → R.<name> (GB/T 131-2006)."""
        from .pmi import view_rough

        return view_rough(self, name, value, ref, param, removal, process, at, length)

    @mutator("wavy")
    def wavy(self, name, points):
        """Thin wavy line (local section / break boundary) through ``points`` → W.<view>.<name>."""
        from .views import view_wavy

        return view_wavy(self, name, points)

    # ---- internal helpers -------------------------------------------------------------
    def _p(self, p, what="点"):
        return resolve_point(self._d, p, view=self.name, what=what)

    def _edge(self, scope_name, intent, feature=None):
        v = self.name
        intent = dict(intent)
        ename = intent.pop("name", None)
        tags = intent.pop("tags", ())
        if feature is None:
            eid = self._d._alloc("E", (v,))
        elif ename is not None:
            eid = self._d._alloc("E", (v, scope_name), name=ename)
        else:
            eid = self._d._alloc("E", (v, scope_name), child=True)
        intent = {"view": v, **intent}
        refs = [self._id]
        if feature is not None:
            intent["feature"] = feature
            refs.append(feature)
        return self._d._add(Edge(self._d, eid, intent, refs=refs, tags=tags))

    def _feature(self, name, intent):
        fid = f"F.{self.name}.{check_name(name)}"
        if fid in self._d._els:
            self._d._add(Feature(self._d, fid, {}))  # raises DuplicateId with a suggestion
        f = Feature(self._d, fid, {"view": self.name, **intent, "edges": []}, refs=[self._id])
        return self._d._add(f)

    def _feature_edges(self, f, edge_intents):
        for ei in edge_intents:
            e = self._edge(f.id.split(".")[-1], ei, feature=f.id)
            f._intent["edges"].append(e.id)
        return f

    def _center(self, name, intent, refs=()):
        cid = self._d._alloc("C", (self.name,), name)
        c = CenterLine(self._d, cid, {"view": self.name, **intent}, refs=[self._id, *refs])
        return self._d._add(c)

    def _single(self, name, ftype, edge_intent, extra=None):
        if name is None:
            return self._edge(None, edge_intent)
        f = self._feature(name, {"type": ftype, **(extra or {})})
        self._feature_edges(f, [edge_intent])
        return f.edges[0]

    def _poly(self, name, ftype, pts, role, closed):
        segs = list(zip(pts, pts[1:] + pts[:1] if closed else pts[1:]))
        intents = [{"shape": "line", "p1": _pt(a), "p2": _pt(b), "role": role} for a, b in segs]
        if name is None:  # multi-edge shapes always get a feature, auto-named <type>_<n>
            name = self._d._auto_name("F", (self.name,), ftype)
        f = self._feature(name, {"type": ftype, "closed": closed, "points": [_pt(p) for p in pts]})
        return self._feature_edges(f, intents)

    # ---- public geometry API ------------------------------------------------------------
    @mutator("line")
    def line(self, p1, p2, role="thick", name=None):
        a, b = self._p(p1, "p1"), self._p(p2, "p2")
        return self._single(
            name, "line", {"shape": "line", "p1": _pt(a), "p2": _pt(b), "role": _role(role)}
        )

    @mutator("polyline")
    def polyline(self, points, role="thick", name=None, closed=False):
        pts = [self._p(p) for p in points]
        closed = bool(closed)
        if closed and len(pts) >= 4 and math.dist(pts[0], pts[-1]) < EPS:
            pts = pts[:-1]
        min_pts = 3 if closed else 2
        if len(pts) < min_pts:
            raise InvalidArgument(
                f"polyline{'（闭合）' if closed else ''} 至少要 {min_pts} 个点",
                values={"n": len(pts), "closed": closed},
            )
        return self._poly(name, "polyline", pts, _role(role), closed=closed)

    @mutator("polygon")
    def polygon(self, points, role="thick", name=None):
        pts = [self._p(p) for p in points]
        if len(pts) < 3:
            raise InvalidArgument("polygon 至少要 3 个点", values={"n": len(pts)})
        return self._poly(name, "polygon", pts, _role(role), closed=True)

    @mutator("rect")
    def rect(self, corner, w, h, role="thick", name=None):
        x, y = self._p(corner, "corner")
        w, h = num(w, "w"), num(h, "h")
        if w <= 0 or h <= 0:
            raise InvalidArgument("rect 的宽高必须为正", values={"w": w, "h": h})
        pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        return self._poly(name, "rect", pts, _role(role), closed=True)

    @mutator("circle")
    def circle(self, center, r, role="thick", name=None):
        c, r = self._p(center, "center"), num(r, "r")
        if r <= 0:
            raise InvalidArgument("圆的半径必须为正", values={"r": r})
        ei = {"shape": "circle", "c": _pt(c), "r": r, "role": _role(role)}
        return self._single(name, "circle", ei, {"closed": True, "c": _pt(c), "r": r})

    @mutator("arc")
    def arc(self, center, r, start, end, role="thick", name=None):
        c, r = self._p(center, "center"), num(r, "r")
        if r <= 0:
            raise InvalidArgument("圆弧的半径必须为正", values={"r": r})
        ei = {
            "shape": "arc",
            "c": _pt(c),
            "r": r,
            "start": num(start, "start"),
            "end": num(end, "end"),
            "role": _role(role),
        }
        return self._single(name, "arc", ei)

    @mutator("turned")
    def turned(
        self,
        name,
        profile,
        axis=0,
        role="thick",
        bore=None,
        cut=None,
        half="top",
        holes=(),
        grooves=(),
        hidden=True,
        hub_keyway=False,
    ):
        """Turned (revolved) part from the upper half profile [(x, r) or (x, r, "name"), ...].
        ``bore`` inner profile, ``cut`` None/"full"/"half", ``holes`` axial holes, ``grooves``
        undercuts spliced into the profile (SPEC M1 §4)."""
        from . import revolve

        pts, names = [], {}
        for k, p in enumerate(profile):
            if len(p) == 3:
                names[k] = check_name(p[2], "轮廓段名")
            pts.append((num(p[0], "profile.x"), num(p[1], "profile.r")))
        if len(pts) < 2:
            raise InvalidArgument("turned 的 profile 至少要 2 个点", values={"n": len(pts)})
        for (x0, _), (x1, _) in zip(pts, pts[1:]):
            if x1 < x0 - EPS:
                raise InvalidArgument(
                    "turned 的 profile 中 x 必须单调不减", values={"x0": x0, "x1": x1}
                )
        if any(r <= 0 for _, r in pts):
            raise InvalidArgument(
                "turned 的 profile 中 r 必须为正", values={"r": [r for _, r in pts]}
            )
        gl = []
        for g in grooves or ():
            g = {
                k: (num(v, k) if k in ("x", "w", "d", "depth") and v is not None else v)
                for k, v in dict(g).items()
            }
            g["name"] = check_name(g.get("name"), "退刀槽名")
            gl.append(g)
        pts, names, gl = revolve.splice_grooves(pts, names, gl)
        ax = num(axis, "axis")
        role = _role(role)
        bpts = [(num(x, "bore.x"), num(r, "bore.r")) for x, r in (bore or ())]
        hl = []
        for h in holes or ():
            h = dict(h)
            for k in ("r", "d", "x0", "x1", "depth"):
                if h.get(k) is not None:
                    h[k] = num(h[k], f"holes.{k}")
            if h.get("name") is not None:
                check_name(h["name"], "孔名")
            hl.append(h)
        if not (bpts or cut or hl):
            intents = self._turned_m0(pts, ax, role, names)
            loops, hcs = [], []
        else:
            kw = None
            if hub_keyway:
                from . import res

                if not (bpts and cut):
                    raise InvalidArgument("hub_keyway 需要 bore 和 cut（剖视里画轮毂键槽）")
                k = res.key(2 * bpts[0][1])
                kw = {
                    "b": k["b"],
                    "t2": k["t2"],
                    "t1": k["t1"],
                    "h": k["h"],
                    "d": 2 * bpts[0][1],
                    "std": k.get("std"),
                }
            edges, loops, hcs = revolve.build(pts, bpts, cut, half, hl, hidden, role, kw)
            intents = []
            for e in edges:
                ei = {
                    "shape": "line",
                    "p1": [e["p1"][0], ax + e["p1"][1]],
                    "p2": [e["p2"][0], ax + e["p2"][1]],
                    "role": e["role"],
                }
                seg = e.get("seg")
                if seg and seg[0] == "o" and seg[1] in names:
                    ei["name"] = names[seg[1]] + seg[2]
                if e.get("tags"):
                    ei["tags"] = e["tags"]
                intents.append(ei)
        f = self._feature(
            name,
            {
                "type": "turned",
                "profile": [list(p) for p in pts],
                "axis": ax,
                "names": {v: k for k, v in names.items()},
                "bore": [list(p) for p in bpts] or None,
                "cut": cut,
                "half": half,
                "holes": [{k: v for k, v in h.items() if not k.startswith("_")} for h in hl],
                "grooves": [g["name"] for g in gl],
                "hidden": hidden,
                "hatch": None,
                "hub_keyway": kw if (bpts or cut or hl) else None,
            },
        )
        self._feature_edges(f, intents)
        c = self._center(
            name, {"type": "line", "p1": [pts[0][0], ax], "p2": [pts[-1][0], ax]}, refs=[f.id]
        )
        f._intent["centers"] = [c.id]
        for k, (p1, p2, hname) in enumerate(hcs, 1):
            cc = self._center(
                f"{name}_{hname or 'hole'}_{k}",
                {"type": "line", "p1": [p1[0], ax + p1[1]], "p2": [p2[0], ax + p2[1]]},
                refs=[f.id],
            )
            f._intent["centers"].append(cc.id)
        for g in gl:
            gi = {k: g[k] for k in ("x0", "x1", "w", "r", "rg")}
            self._feature(
                g["name"],
                {
                    "type": "groove",
                    "on": f.id,
                    **gi,
                    "d": 2 * g["rg"],
                    "axis": ax,
                    "kind": g.get("kind", "undercut"),
                    "std": g.get("std"),
                },
            )._refs.append(f.id)
        if loops:
            from .annotate import Hatch

            hid = f"H.{self.name}.{name}"
            lps = [{"points": [[x, ax + y] for x, y in lp]} for lp in loops]
            self._d._add(
                Hatch(self._d, hid, {"view": self.name, "loops": lps}, refs=[self._id, f.id])
            )
            f._intent["hatch"] = hid
        return f

    def _turned_m0(self, pts, ax, role, names):
        """M0 outline (edge order kept stable): top, bottom, then the corner verticals."""
        top, bottom = [], []
        for i, ((x0, r0), (x1, r1)) in enumerate(zip(pts, pts[1:])):
            if abs(x1 - x0) > EPS:
                t = {"shape": "line", "p1": [x0, ax + r0], "p2": [x1, ax + r1], "role": role}
                b = {"shape": "line", "p1": [x0, ax - r0], "p2": [x1, ax - r1], "role": role}
                if i in names:
                    t["name"], b["name"] = names[i], names[i] + "_lo"
                top.append(t)
                bottom.append(b)
        verticals = []
        for x in sorted({x for x, _ in pts}):
            idx = [i for i, (px, _) in enumerate(pts) if abs(px - x) <= EPS]
            rmax = max(pts[i][1] for i in idx)
            corner = idx[0] == 0 or idx[-1] == len(pts) - 1 or len(idx) > 1
            if not corner:
                i = idx[0]
                (xa, ra), (xb, rb), (xc, rc) = pts[i - 1], pts[i], pts[i + 1]
                corner = abs((xb - xa) * (rc - rb) - (rb - ra) * (xc - xb)) > 1e-9
            if corner:
                verticals.append(
                    {"shape": "line", "p1": [x, ax - rmax], "p2": [x, ax + rmax], "role": role}
                )
        return top + bottom + verticals

    @mutator("centerline")
    def centerline(self, p1, p2, name=None):
        a, b = self._p(p1, "p1"), self._p(p2, "p2")
        return self._center(name, {"type": "line", "p1": _pt(a), "p2": _pt(b)})

    @mutator("center_mark")
    def center_mark(self, center, r, name=None):
        c, r = self._p(center, "center"), num(r, "r")
        if r <= 0:
            raise InvalidArgument("center_mark 的半径必须为正", values={"r": r})
        return self._center(name, {"type": "mark", "c": _pt(c), "r": r})

    @mutator("holes_on_circle")
    def holes_on_circle(self, name, center, pcd, n, d, start=90, role="thick"):
        c = self._p(center, "center")
        pcd, dd, start = num(pcd, "pcd"), num(d, "d"), num(start, "start")
        n = int(num(n, "n"))
        if n < 1 or pcd <= 0 or dd <= 0:
            raise InvalidArgument(
                "holes_on_circle 需要 n≥1、pcd>0、d>0", values={"n": n, "pcd": pcd, "d": dd}
            )
        R = pcd / 2
        centers = []
        for k in range(n):
            a = math.radians(start + 360.0 * k / n)
            centers.append((c[0] + R * math.cos(a), c[1] + R * math.sin(a), a))
        f = self._feature(
            name, {"type": "holes", "c": _pt(c), "pcd": pcd, "n": n, "d": dd, "start": start}
        )
        self._feature_edges(
            f,
            [
                {"shape": "circle", "c": [x, y], "r": dd / 2, "role": _role(role)}
                for x, y, _ in centers
            ],
        )
        cids = [self._center(name, {"type": "circle", "c": _pt(c), "r": R}, refs=[f.id]).id]
        for k, (x, y, a) in enumerate(centers, 1):
            ux, uy = math.cos(a), math.sin(a)
            h = dd / 2
            cl = CenterLine(
                self._d,
                f"C.{self.name}.{name}.{k}",
                {
                    "view": self.name,
                    "type": "line",
                    "p1": [x - h * ux, y - h * uy],
                    "p2": [x + h * ux, y + h * uy],
                    "split": True,
                },
                refs=[self._id, f.id],
            )
            cids.append(self._d._add(cl).id)
        f._intent["centers"] = cids
        return f
