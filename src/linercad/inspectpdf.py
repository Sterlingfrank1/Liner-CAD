"""PDF engineering drawing inspection (``lcad inspect <file.pdf>``).

Single-responsibility module: renders page 1 to a full-page PNG, extracts any text layer, counts
vector paths and raster images, and produces 2–4 higher-resolution detail crops (main drawing area,
densest local detail area, bottom-right title block / table area, plus an optional secondary region).
"""

from __future__ import annotations

import hashlib
import math
import tempfile
from collections import deque
from pathlib import Path

from .errors import InvalidArgument, NotFound

PT_TO_MM = 25.4 / 72.0
FULL_DPI = 200
CROP_DPI = 400

_GRID_X = 80
_GRID_Y = 56


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _clamp_rect(r, bounds):
    """Clamp (x0, y0, x1, y1) inside page bounds (0, 0, W, H), guaranteeing positive extent."""
    bx0, by0, bx1, by1 = bounds
    x0 = max(bx0, min(bx1, float(r[0])))
    y0 = max(by0, min(by1, float(r[1])))
    x1 = max(bx0, min(bx1, float(r[2])))
    y1 = max(by0, min(by1, float(r[3])))
    if x1 <= x0 + 1.0:
        cx = 0.5 * (x0 + x1)
        x0 = max(bx0, cx - 2.0)
        x1 = min(bx1, max(x0 + 2.0, cx + 2.0))
    if y1 <= y0 + 1.0:
        cy = 0.5 * (y0 + y1)
        y0 = max(by0, cy - 2.0)
        y1 = min(by1, max(y0 + 2.0, cy + 2.0))
    return (x0, y0, x1, y1)


def _pad_and_clamp(r, pad, bounds):
    return _clamp_rect((r[0] - pad, r[1] - pad, r[2] + pad, r[3] + pad), bounds)


def _box_area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _rect_iou(a, b) -> float:
    ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
    ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    aa = max(1e-9, _box_area(a))
    ab = max(1e-9, _box_area(b))
    return inter / max(1e-9, aa + ab - inter)


def _rect_overlap_ratio(a, b) -> float:
    """Intersection area divided by min(area(a), area(b))."""
    ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
    ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    smaller = min(max(1e-9, _box_area(a)), max(1e-9, _box_area(b)))
    return inter / smaller


def _union_boxes(boxes):
    if not boxes:
        return None
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _extract_content_boxes(page, drawings, image_info, text_blocks):
    """Collect display-coordinate boxes after stripping outer page border / sheet frame."""
    import pymupdf

    rect = page.rect
    W, H = float(rect.width), float(rect.height)
    bounds = (0.0, 0.0, W, H)
    rot_mat = page.rotation_matrix

    fx0, fy0, fx1, fy1 = 0.0, 0.0, W, H
    found_frame = False
    raw_items: list[tuple[float, float, float, float, float]] = []  # (x0, y0, x1, y1, weight)

    for d in drawings:
        r = d.get("rect")
        if r is None or r.is_infinite:
            continue
        dr = r * rot_mat
        x0 = max(0.0, min(W, float(dr.x0)))
        y0 = max(0.0, min(H, float(dr.y0)))
        x1 = max(0.0, min(W, float(dr.x1)))
        y1 = max(0.0, min(H, float(dr.y1)))
        w, h = x1 - x0, y1 - y0
        if w < 1e-4 and h < 1e-4:
            continue

        # Full-page border / inner sheet frame rectangle
        if w >= 0.78 * W and h >= 0.78 * H:
            found_frame = True
            if x0 <= 0.12 * W:
                fx0 = max(fx0, x0)
            if y0 <= 0.12 * H:
                fy0 = max(fy0, y0)
            if x1 >= 0.88 * W:
                fx1 = min(fx1, x1)
            if y1 >= 0.88 * H:
                fy1 = min(fy1, y1)
            continue

        # Long horizontal sheet-frame line near top or bottom margin
        if w >= 0.75 * W and h <= 0.03 * H and (y1 <= 0.12 * H or y0 >= 0.88 * H):
            found_frame = True
            if y1 <= 0.12 * H:
                fy0 = max(fy0, y1)
            else:
                fy1 = min(fy1, y0)
            continue

        # Long vertical sheet-frame line near left or right margin
        if h >= 0.75 * H and w <= 0.03 * W and (x1 <= 0.12 * W or x0 >= 0.88 * W):
            found_frame = True
            if x1 <= 0.12 * W:
                fx0 = max(fx0, x1)
            else:
                fx1 = min(fx1, x0)
            continue

        raw_items.append((x0, y0, x1, y1, 1.0))

    for ii in image_info:
        bbox = ii.get("bbox")
        if not bbox:
            continue
        ir = pymupdf.Rect(bbox) * rot_mat
        x0 = max(0.0, min(W, float(ir.x0)))
        y0 = max(0.0, min(H, float(ir.y0)))
        x1 = max(0.0, min(W, float(ir.x1)))
        y1 = max(0.0, min(H, float(ir.y1)))
        if x1 - x0 > 1.0 and y1 - y0 > 1.0:
            raw_items.append((x0, y0, x1, y1, 3.0))

    for tb in text_blocks:
        b = tb["bbox"]
        x0 = max(0.0, min(W, float(b[0])))
        y0 = max(0.0, min(H, float(b[1])))
        x1 = max(0.0, min(W, float(b[2])))
        y1 = max(0.0, min(H, float(b[3])))
        if x1 - x0 > 0.5 or y1 - y0 > 0.5:
            raw_items.append((x0, y0, x1, y1, 2.0))

    if found_frame and fx1 > fx0 + 0.5 * W and fy1 > fy0 + 0.5 * H:
        inner = (fx0, fy0, fx1, fy1)
        inside = [
            it
            for it in raw_items
            if (fx0 - 1.0) <= 0.5 * (it[0] + it[2]) <= (fx1 + 1.0)
            and (fy0 - 1.0) <= 0.5 * (it[1] + it[3]) <= (fy1 + 1.0)
        ]
        if inside:
            raw_items = inside
    else:
        inner = bounds

    return raw_items, inner, bounds


def _cluster_grid(items, bounds, nx=_GRID_X, ny=_GRID_Y, dilate=1):
    """Cluster items on a coarse grid into connected components with total weight & bbox."""
    W, H = bounds[2] - bounds[0], bounds[3] - bounds[1]
    cw = max(1e-6, W / nx)
    ch = max(1e-6, H / ny)

    occ = [[False] * nx for _ in range(ny)]
    density = [[0.0] * nx for _ in range(ny)]
    cell_boxes: dict[tuple[int, int], list[tuple[float, float, float, float]]] = {}

    for x0, y0, x1, y1, wt in items:
        cx = 0.5 * (x0 + x1)
        cy = 0.5 * (y0 + y1)
        cgx = max(0, min(nx - 1, int(cx / cw)))
        cgy = max(0, min(ny - 1, int(cy / ch)))
        density[cgy][cgx] += wt

        gx0 = max(0, min(nx - 1, int(x0 / cw)))
        gx1 = max(0, min(nx - 1, int(x1 / cw)))
        gy0 = max(0, min(ny - 1, int(y0 / ch)))
        gy1 = max(0, min(ny - 1, int(y1 / ch)))

        if (gx1 - gx0 + 1) * (gy1 - gy0 + 1) > int(0.45 * nx * ny):
            occ[cgy][cgx] = True
            cell_boxes.setdefault((cgx, cgy), []).append((x0, y0, x1, y1))
            continue

        for gy in range(gy0, gy1 + 1):
            for gx in range(gx0, gx1 + 1):
                occ[gy][gx] = True
        cell_boxes.setdefault((cgx, cgy), []).append((x0, y0, x1, y1))

    if dilate > 0:
        dil = [[False] * nx for _ in range(ny)]
        for gy in range(ny):
            for gx in range(nx):
                if not occ[gy][gx]:
                    continue
                for dy in range(-dilate, dilate + 1):
                    ny_ = gy + dy
                    if 0 <= ny_ < ny:
                        for dx in range(-dilate, dilate + 1):
                            nx_ = gx + dx
                            if 0 <= nx_ < nx:
                                dil[ny_][nx_] = True
    else:
        dil = occ

    visited = [[False] * nx for _ in range(ny)]
    clusters = []
    for sy in range(ny):
        for sx in range(nx):
            if not dil[sy][sx] or visited[sy][sx]:
                continue
            q = deque([(sx, sy)])
            visited[sy][sx] = True
            comp_boxes = []
            weight = 0.0
            cells = 0
            while q:
                gx, gy = q.popleft()
                if occ[gy][gx]:
                    cells += 1
                    weight += density[gy][gx]
                    if (gx, gy) in cell_boxes:
                        comp_boxes.extend(cell_boxes[(gx, gy)])
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    nx_, ny_ = gx + dx, gy + dy
                    if 0 <= nx_ < nx and 0 <= ny_ < ny and dil[ny_][nx_] and not visited[ny_][nx_]:
                        visited[ny_][nx_] = True
                        q.append((nx_, ny_))
            if comp_boxes:
                bb = _union_boxes(comp_boxes)
                clusters.append(
                    {"bbox": bb, "weight": weight, "cells": cells, "area": _box_area(bb)}
                )

    return clusters, density, cw, ch


def _densest_window(
    density, cw, ch, bounds, region_box, win_w_cells, win_h_cells, exclude_box=None
):
    """Find the highest-density sliding window inside ``region_box``."""
    ny = len(density)
    nx = len(density[0]) if ny else 0
    if nx == 0 or ny == 0:
        return None

    gx_lo = max(0, min(nx - 1, int(math.floor(region_box[0] / cw))))
    gx_hi = max(0, min(nx - 1, int(math.ceil(region_box[2] / cw)) - 1))
    gy_lo = max(0, min(ny - 1, int(math.floor(region_box[1] / ch))))
    gy_hi = max(0, min(ny - 1, int(math.ceil(region_box[3] / ch)) - 1))

    ww = max(3, min(win_w_cells, gx_hi - gx_lo + 1))
    wh = max(3, min(win_h_cells, gy_hi - gy_lo + 1))

    masked = [[0.0] * nx for _ in range(ny)]
    for gy in range(gy_lo, gy_hi + 1):
        cy = (gy + 0.5) * ch
        for gx in range(gx_lo, gx_hi + 1):
            cx = (gx + 0.5) * cw
            if exclude_box is not None and (
                exclude_box[0] <= cx <= exclude_box[2] and exclude_box[1] <= cy <= exclude_box[3]
            ):
                continue
            masked[gy][gx] = density[gy][gx]

    ps = [[0.0] * (nx + 1) for _ in range(ny + 1)]
    for gy in range(ny):
        row_sum = 0.0
        for gx in range(nx):
            row_sum += masked[gy][gx]
            ps[gy + 1][gx + 1] = ps[gy][gx + 1] + row_sum

    best_score = 0.0
    best_pos = None
    for gy in range(gy_lo, gy_hi - wh + 2):
        for gx in range(gx_lo, gx_hi - ww + 2):
            score = ps[gy + wh][gx + ww] - ps[gy][gx + ww] - ps[gy + wh][gx] + ps[gy][gx]
            if score > best_score:
                best_score = score
                best_pos = (gx, gy)

    if best_pos is None or best_score <= 0.0:
        return None
    gx, gy = best_pos
    return _clamp_rect((gx * cw, gy * ch, (gx + ww) * cw, (gy + wh) * ch), bounds)


def _is_corner_stamp(bb, inner):
    """Small upside-down drawing-number stamp tucked in the top-left corner."""
    ix0, iy0, ix1, iy1 = inner
    iW, iH = max(1.0, ix1 - ix0), max(1.0, iy1 - iy0)
    return bb[2] <= ix0 + 0.28 * iW and bb[3] <= iy0 + 0.14 * iH and _box_area(bb) < 0.03 * iW * iH


def _in_title_zone(it, inner) -> bool:
    """Bottom-right title block, adjacent tolerance table, or right-aligned parameter table."""
    ix0, iy0, ix1, iy1 = inner
    iW, iH = max(1.0, ix1 - ix0), max(1.0, iy1 - iy0)
    cx = 0.5 * (it[0] + it[2])
    cy = 0.5 * (it[1] + it[3])
    # Main bottom-right title block + adjacent tolerance table (bottom ~22% band, right ~69%)
    if cx >= ix0 + 0.31 * iW and cy >= iy0 + 0.79 * iH and it[1] >= iy0 + 0.76 * iH:
        return True
    # Compact parameter/spec table stacked right above the title block (far right ~38%, bottom ~27%)
    if cx >= ix0 + 0.62 * iW and cy >= iy0 + 0.75 * iH and it[1] >= iy0 + 0.73 * iH:
        return True
    return False


def _select_crops(items, inner, bounds):
    """Select 2–4 high-resolution crop regions: main, detail, title, and optional secondary."""
    W, H = bounds[2] - bounds[0], bounds[3] - bounds[1]
    ix0, iy0, ix1, iy1 = inner
    iW, iH = max(1.0, ix1 - ix0), max(1.0, iy1 - iy0)
    pad = max(8.0, 0.014 * min(W, H))

    # 1. Bottom-right title block / tolerance & parameter table region
    title_items = [it for it in items if _in_title_zone(it, inner)]
    body_items = [it for it in items if not _in_title_zone(it, inner)]

    if title_items:
        # Keep only clusters belonging/adjacent to the rightmost title block so detached
        # trailing characters from bottom-left technical notes stay in the body.
        t_clusters, _, _, _ = _cluster_grid(title_items, bounds, _GRID_X, _GRID_Y, dilate=1)
        if t_clusters:
            # Anchor on the cluster closest to the bottom-right corner (largest x1 + y1)
            t_clusters.sort(key=lambda c: (c["bbox"][2] + c["bbox"][3], c["area"]), reverse=True)
            t_raw = t_clusters[0]["bbox"]
            kept_boxes = [t_raw]
            for c in t_clusters[1:]:
                bb = c["bbox"]
                gap_x = max(0.0, bb[0] - t_raw[2], t_raw[0] - bb[2])
                gap_y = max(0.0, bb[1] - t_raw[3], t_raw[1] - bb[3])
                if gap_x <= 0.08 * iW and gap_y <= 0.08 * iH:
                    kept_boxes.append(bb)
                    t_raw = _union_boxes(kept_boxes)
                else:
                    # Return detached left-side fragments to body_items
                    for it in title_items:
                        if (
                            bb[0] - 1.0 <= 0.5 * (it[0] + it[2]) <= bb[2] + 1.0
                            and bb[1] - 1.0 <= 0.5 * (it[1] + it[3]) <= bb[3] + 1.0
                        ):
                            body_items.append(it)
        else:
            t_raw = _union_boxes([(it[0], it[1], it[2], it[3]) for it in title_items])
        t_clamped = (
            max(ix0 + 0.30 * iW, t_raw[0]),
            max(iy0 + 0.62 * iH, t_raw[1]),
            min(ix1, t_raw[2]),
            min(iy1, t_raw[3]),
        )
        if (t_clamped[2] - t_clamped[0]) < 0.18 * iW or (t_clamped[3] - t_clamped[1]) < 0.12 * iH:
            title_box = _clamp_rect(
                (
                    min(t_clamped[0] - pad, ix1 - 0.35 * iW),
                    min(t_clamped[1] - pad, iy1 - 0.25 * iH),
                    ix1,
                    iy1,
                ),
                bounds,
            )
        else:
            title_box = _pad_and_clamp(t_clamped, pad, bounds)
    else:
        title_box = _clamp_rect((ix0 + 0.55 * iW, iy0 + 0.68 * iH, ix1, iy1), bounds)

    # 2. Cluster remaining body items (after title block & frame removal)
    body_clusters, density, cw, ch = _cluster_grid(body_items, bounds, _GRID_X, _GRID_Y, dilate=1)

    non_stamp = [c for c in body_clusters if not _is_corner_stamp(c["bbox"], inner)]
    candidates = non_stamp or body_clusters

    def _main_score(c):
        bb = c["bbox"]
        score = c["area"] + 20.0 * c["cells"]
        # Favor drawing views occupying the central/upper canvas over bottom-left tech-notes blocks
        if bb[1] < iy0 + 0.55 * iH:
            score *= 1.3
        if bb[2] < ix0 + 0.44 * iW and bb[1] > iy0 + 0.55 * iH:
            score *= 0.45
        return score

    candidates.sort(key=_main_score, reverse=True)

    if candidates:
        primary = candidates[0]
        main_raw = primary["bbox"]
        secondary_cands = []
        for c in candidates[1:]:
            if c["area"] < 0.004 * iW * iH and c["cells"] < 6:
                continue
            bb = c["bbox"]
            gap_x = max(0.0, bb[0] - main_raw[2], main_raw[0] - bb[2])
            gap_y = max(0.0, bb[1] - main_raw[3], main_raw[1] - bb[3])
            if gap_x <= 0.035 * iW and gap_y <= 0.035 * iH:
                main_raw = _union_boxes([main_raw, bb])
            else:
                secondary_cands.append(c)
        main_box = _pad_and_clamp(main_raw, pad, bounds)
        if (main_box[2] - main_box[0]) < 0.20 * iW:
            cx = 0.5 * (main_box[0] + main_box[2])
            main_box = _clamp_rect(
                (cx - 0.15 * iW, main_box[1], cx + 0.15 * iW, main_box[3]), bounds
            )
        if (main_box[3] - main_box[1]) < 0.20 * iH:
            cy = 0.5 * (main_box[1] + main_box[3])
            main_box = _clamp_rect(
                (main_box[0], cy - 0.15 * iH, main_box[2], cy + 0.15 * iH), bounds
            )
    else:
        secondary_cands = []
        main_box = _clamp_rect((ix0, iy0, ix0 + 0.72 * iW, iy0 + 0.72 * iH), bounds)

    # 3. Densest local detail region (tighter zoom inside main drawing area)
    main_w_cells = max(4, int(round((main_box[2] - main_box[0]) / cw)))
    main_h_cells = max(4, int(round((main_box[3] - main_box[1]) / ch)))
    win_w = max(8, min(int(round(0.26 * _GRID_X)), max(6, int(round(0.55 * main_w_cells)))))
    win_h = max(6, min(int(round(0.32 * _GRID_Y)), max(6, int(round(0.55 * main_h_cells)))))

    detail_box = _densest_window(
        density, cw, ch, bounds, main_box, win_w, win_h, exclude_box=title_box
    )
    if detail_box is not None:
        detail_box = _pad_and_clamp(detail_box, pad * 0.5, bounds)
        if _rect_iou(detail_box, main_box) > 0.72:
            cx = 0.5 * (detail_box[0] + detail_box[2])
            cy = 0.5 * (detail_box[1] + detail_box[3])
            hw = max(0.12 * iW, 0.28 * (main_box[2] - main_box[0]))
            hh = max(0.12 * iH, 0.28 * (main_box[3] - main_box[1]))
            detail_box = _clamp_rect((cx - hw, cy - hh, cx + hw, cy + hh), bounds)
    else:
        cx = 0.5 * (main_box[0] + main_box[2])
        cy = 0.5 * (main_box[1] + main_box[3])
        hw = max(0.14 * iW, 0.28 * (main_box[2] - main_box[0]))
        hh = max(0.14 * iH, 0.28 * (main_box[3] - main_box[1]))
        detail_box = _clamp_rect((cx - hw, cy - hh, cx + hw, cy + hh), bounds)

    selected: list[tuple[str, tuple[float, float, float, float]]] = [
        ("main", main_box),
        ("detail", detail_box),
        ("title", title_box),
    ]

    # 4. Optional 4th crop: distinct secondary view or technical notes block
    for c in secondary_cands:
        bb = _pad_and_clamp(c["bbox"], pad, bounds)
        if (bb[2] - bb[0]) < 0.08 * iW or (bb[3] - bb[1]) < 0.08 * iH:
            continue
        if any(_rect_overlap_ratio(bb, existing) > 0.45 for _, existing in selected):
            continue
        selected.append(("secondary", bb))
        break

    return selected


def inspect(path, tmp_dir=None) -> dict:
    """Inspect page 1 of a PDF drawing: metadata, text layer, vector/image counts, full-page PNG
    (200 dpi), and 2–4 higher-resolution detail crop PNGs (400 dpi)."""
    import pymupdf

    p = Path(path)
    if not p.is_file():
        raise NotFound(
            f"找不到 PDF 文件 {p}",
            values={"path": str(p)},
            hint="请检查 PDF 文件路径是否正确",
        )
    try:
        doc = pymupdf.open(p)
    except Exception as e:  # noqa: BLE001
        raise InvalidArgument(
            f"读不了 PDF {p.name}：{type(e).__name__}: {e}",
            values={"path": str(p)},
        ) from e

    try:
        if getattr(doc, "needs_pass", False):
            raise InvalidArgument(
                f"PDF {p.name} 已加密，无法读取",
                values={"path": str(p)},
            )
        page_count = int(doc.page_count)
        if page_count < 1:
            raise InvalidArgument(
                f"PDF {p.name} 没有有效页面",
                values={"path": str(p)},
            )

        page = doc[0]
        rect = page.rect
        page_size_mm = [
            round(float(rect.width) * PT_TO_MM, 2),
            round(float(rect.height) * PT_TO_MM, 2),
        ]

        raw_blocks = page.get_text("blocks")
        text_blocks = []
        for b in raw_blocks:
            if len(b) >= 7 and b[6] == 0:
                txt = str(b[4]).strip()
                if txt:
                    text_blocks.append(
                        {
                            "text": txt,
                            "bbox": [
                                round(float(b[0]), 2),
                                round(float(b[1]), 2),
                                round(float(b[2]), 2),
                                round(float(b[3]), 2),
                            ],
                        }
                    )
        has_text_layer = bool(text_blocks)
        text = "\n".join(tb["text"] for tb in text_blocks)

        drawings = page.get_drawings()
        path_count = int(len(drawings))
        images = page.get_images(full=True)
        image_info = page.get_image_info(xrefs=True)
        image_count = int(len(images) if images else len(image_info))

        folder = (
            Path(tmp_dir) / "inspect"
            if tmp_dir
            else Path(tempfile.gettempdir()) / "linercad-inspect" / "inspect"
        )
        folder.mkdir(parents=True, exist_ok=True)
        h8 = _file_hash(p)[:8]
        prefix = f"inspect-{p.stem}-{h8}"

        full_png = folder / f"{prefix}-page1.png"
        try:
            pix = page.get_pixmap(dpi=FULL_DPI, alpha=False)
            pix.save(str(full_png))
        except Exception as e:  # noqa: BLE001
            raise InvalidArgument(
                f"渲染 PDF 页面失败 {p.name}：{type(e).__name__}: {e}",
                values={"path": str(p)},
            ) from e

        items, inner, bounds = _extract_content_boxes(page, drawings, image_info, text_blocks)
        crop_specs = _select_crops(items, inner, bounds)

        crops = []
        for kind, box in crop_specs:
            rbox = [round(float(v), 2) for v in box]
            clip = pymupdf.Rect(box[0], box[1], box[2], box[3])
            cpath = folder / f"{prefix}-{kind}.png"
            try:
                cpix = page.get_pixmap(clip=clip, dpi=CROP_DPI, alpha=False)
                cpix.save(str(cpath))
            except Exception as e:  # noqa: BLE001
                raise InvalidArgument(
                    f"渲染 PDF 局部裁剪失败 {p.name}（{kind}）：{type(e).__name__}: {e}",
                    values={"path": str(p), "kind": kind},
                ) from e
            crops.append(
                {
                    "path": str(cpath),
                    "kind": kind,
                    "region": rbox,
                    "bbox": rbox,
                    "dpi": CROP_DPI,
                }
            )

        return {
            "ok": True,
            "file": str(p),
            "page_count": page_count,
            "page_size_mm": page_size_mm,
            "has_text_layer": has_text_layer,
            "text": text,
            "text_blocks": text_blocks,
            "path_count": path_count,
            "image_count": image_count,
            "png": str(full_png),
            "crops": crops,
        }
    finally:
        doc.close()


inspect_pdf = inspect
