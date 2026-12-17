"""Regression tests for ``lcad inspect <file.pdf>`` and ``linercad.inspectpdf``."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pymupdf
import pytest

from linercad import inspectpdf
from linercad.errors import InvalidArgument, NotFound

MM_TO_PT = 72.0 / 25.4


def _lcad(cwd, *args):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run(
        [sys.executable, "-m", "linercad", "-C", str(cwd), *args],
        capture_output=True,
        env=env,
    )
    return r.returncode, json.loads(r.stdout.decode("utf-8"))


def _make_tiny_png(path: Path) -> Path:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 24, 16), False)
    pix.set_rect(pix.irect, (40, 120, 200))
    pix.save(str(path))
    return path


def _make_engineering_pdf(path: Path, *, with_text=True, with_image=True, pages=1) -> Path:
    W, H = 420.0 * MM_TO_PT, 297.0 * MM_TO_PT
    doc = pymupdf.open()
    for pno in range(pages):
        page = doc.new_page(width=W, height=H)
        shape = page.new_shape()
        # Outer border + inner sheet frame (10 mm margin)
        shape.draw_rect(pymupdf.Rect(0, 0, W, H))
        m = 10.0 * MM_TO_PT
        shape.draw_rect(pymupdf.Rect(m, m, W - m, H - m))
        # Main drawing geometry in upper-center
        shape.draw_rect(pymupdf.Rect(320, 120, 620, 440))
        shape.draw_circle(pymupdf.Point(470, 280), 60)
        # Dense local detail cluster (hatch / stepped grooves)
        for k in range(25):
            y = 210 + k * 4.5
            shape.draw_line(pymupdf.Point(340, y), pymupdf.Point(420, y))
        # Bottom-right title block + tolerance table
        shape.draw_rect(pymupdf.Rect(650, 680, W - m, H - m))
        shape.draw_line(pymupdf.Point(650, 740), pymupdf.Point(W - m, 740))
        shape.draw_line(pymupdf.Point(900, 680), pymupdf.Point(900, H - m))
        shape.finish(color=(0, 0, 0), width=1.0)
        shape.commit()

        if with_text and pno == 0:
            page.insert_text(pymupdf.Point(440, 105), "DIA 16h7", fontsize=14)
            page.insert_text(pymupdf.Point(700, 720), "PART-001", fontsize=14)
            page.insert_text(pymupdf.Point(920, 780), "TITLE BLOCK", fontsize=12)

        if with_image and pno == 0:
            logo = _make_tiny_png(path.parent / f"_logo_{path.stem}.png")
            page.insert_image(pymupdf.Rect(1020, 695, 1120, 730), filename=str(logo))
            logo.unlink(missing_ok=True)
    doc.save(str(path))
    doc.close()
    return path


def _png_size(path: Path) -> tuple[int, int]:
    pix = pymupdf.Pixmap(str(path))
    return pix.width, pix.height


def test_inspect_pdf_vector_with_text_layer(tmp_path):
    pdf = _make_engineering_pdf(tmp_path / "part_a3.pdf", with_text=True, with_image=True, pages=2)
    out = inspectpdf.inspect(pdf, tmp_dir=tmp_path / "out")

    assert out["ok"] is True
    assert out["file"] == str(pdf)
    assert out["page_count"] == 2
    assert out["page_size_mm"][0] == pytest.approx(420.0, abs=0.2)
    assert out["page_size_mm"][1] == pytest.approx(297.0, abs=0.2)
    assert out["has_text_layer"] is True
    assert "PART-001" in out["text"] and "DIA 16h7" in out["text"]
    assert len(out["text_blocks"]) >= 2
    assert all("text" in b and len(b["bbox"]) == 4 for b in out["text_blocks"])
    assert out["path_count"] > 0
    assert out["image_count"] == 1

    full_png = Path(out["png"])
    assert full_png.is_file() and full_png.stat().st_size > 1000
    assert full_png.parent == (tmp_path / "out" / "inspect")
    full_w, full_h = _png_size(full_png)

    crops = out["crops"]
    assert 2 <= len(crops) <= 4
    kinds = {c["kind"] for c in crops}
    assert {"main", "detail", "title"} <= kinds

    # Verify crops are clamped within page rect and rendered at higher resolution (400 vs 200 dpi)
    W_pt, H_pt = 420.0 * MM_TO_PT, 297.0 * MM_TO_PT
    for c in crops:
        cp = Path(c["path"])
        assert cp.is_file() and cp.stat().st_size > 500
        assert c["dpi"] == 400
        assert c["region"] == c["bbox"] and len(c["region"]) == 4
        x0, y0, x1, y1 = c["region"]
        assert 0.0 <= x0 < x1 <= W_pt + 0.1
        assert 0.0 <= y0 < y1 <= H_pt + 0.1
        cw, ch = _png_size(cp)
        expected_full_region_w = full_w * (x1 - x0) / W_pt
        expected_full_region_h = full_h * (y1 - y0) / H_pt
        assert cw > expected_full_region_w * 1.5
        assert ch > expected_full_region_h * 1.5


def test_inspect_pdf_no_text_scanned_and_blank(tmp_path):
    # 1. Vector-only (no text layer, like text-converted-to-outlines)
    vec_only = _make_engineering_pdf(tmp_path / "outlined.pdf", with_text=False, with_image=False)
    out_v = inspectpdf.inspect(vec_only, tmp_dir=tmp_path / "o1")
    assert out_v["has_text_layer"] is False
    assert out_v["text"] == ""
    assert out_v["text_blocks"] == []
    assert out_v["path_count"] > 0
    assert out_v["image_count"] == 0
    assert 2 <= len(out_v["crops"]) <= 4

    # 2. Scanned / image-only PDF (1 raster image, 0 vector paths, no text)
    scanned = tmp_path / "scanned.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=595)
    img = _make_tiny_png(tmp_path / "_scan.png")
    page.insert_image(page.rect, filename=str(img))
    doc.save(str(scanned))
    doc.close()
    out_s = inspectpdf.inspect(scanned, tmp_dir=tmp_path / "o2")
    assert out_s["has_text_layer"] is False
    assert out_s["text"] == ""
    assert out_s["path_count"] == 0
    assert out_s["image_count"] == 1
    assert 2 <= len(out_s["crops"]) <= 4
    assert all(Path(c["path"]).is_file() for c in out_s["crops"])

    # 3. Completely blank PDF still returns 2..4 fallback crops
    blank = tmp_path / "blank.pdf"
    doc = pymupdf.open()
    doc.new_page(width=595, height=420)
    doc.save(str(blank))
    doc.close()
    out_b = inspectpdf.inspect(blank, tmp_dir=tmp_path / "o3")
    assert out_b["has_text_layer"] is False
    assert out_b["path_count"] == 0 and out_b["image_count"] == 0
    assert 2 <= len(out_b["crops"]) <= 4
    assert all(Path(c["path"]).is_file() for c in out_b["crops"])


def test_inspect_pdf_rotated_page_respects_display_orientation(tmp_path):
    pdf = tmp_path / "rot270.pdf"
    # Portrait mediabox (842 x 1191) rotated 270 deg -> landscape display (1191 x 842 ≈ A3)
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=1191)
    shape = page.new_shape()
    # Frame in unrotated portrait coords
    shape.draw_rect(pymupdf.Rect(20, 20, 822, 1171))
    # Drawing cluster in unrotated coords
    shape.draw_rect(pymupdf.Rect(250, 400, 600, 750))
    for k in range(15):
        shape.draw_line(pymupdf.Point(300, 450 + k * 10), pymupdf.Point(450, 450 + k * 10))
    shape.finish(color=(0, 0, 0), width=1.0)
    shape.commit()
    page.set_rotation(270)
    doc.save(str(pdf))
    doc.close()

    out = inspectpdf.inspect(pdf, tmp_dir=tmp_path / "rot_out")
    assert out["page_size_mm"][0] > out["page_size_mm"][1]
    assert out["page_size_mm"][0] == pytest.approx(420.16, abs=0.5)
    assert out["page_size_mm"][1] == pytest.approx(297.04, abs=0.5)
    assert out["has_text_layer"] is False
    assert 2 <= len(out["crops"]) <= 4
    # Full PNG must be landscape (width > height)
    fw, fh = _png_size(Path(out["png"]))
    assert fw > fh
    for c in out["crops"]:
        x0, y0, x1, y1 = c["region"]
        assert 0.0 <= x0 < x1 <= 1191.1
        assert 0.0 <= y0 < y1 <= 842.1
        assert Path(c["path"]).is_file() and Path(c["path"]).stat().st_size > 200


def test_inspect_pdf_cli_output_dir_drawing_vs_temp(tmp_path):
    pdf = _make_engineering_pdf(tmp_path / "cli_sample.pdf")

    # Outside a drawing directory -> writes to system temp dir, no .linercad created
    plain = tmp_path / "plain"
    plain.mkdir()
    code, out = _lcad(plain, "inspect", str(pdf))
    assert code == 0 and out["ok"] is True
    assert not (plain / ".linercad").exists()
    assert Path(out["png"]).parent.name == "inspect"
    assert Path(out["png"]).is_file()

    # Inside a drawing directory (.linercad exists) -> writes under .linercad/tmp/inspect
    drawing_dir = tmp_path / "my_drawing"
    (drawing_dir / ".linercad").mkdir(parents=True)
    code2, out2 = _lcad(drawing_dir, "inspect", str(pdf))
    assert code2 == 0 and out2["ok"] is True
    expected_dir = (drawing_dir / ".linercad" / "tmp" / "inspect").resolve()
    assert Path(out2["png"]).parent.resolve() == expected_dir
    assert all(Path(c["path"]).parent.resolve() == expected_dir for c in out2["crops"])


def test_inspect_pdf_errors_and_dispatch(tmp_path):
    # Missing PDF -> NotFound (exit 1)
    code, out = _lcad(tmp_path, "inspect", str(tmp_path / "missing.pdf"))
    assert code == 1 and out["ok"] is False and out["error"]["code"] == "not_found"

    # Corrupt PDF -> InvalidArgument (exit 1)
    bad = tmp_path / "corrupt.pdf"
    bad.write_text("not a pdf file", encoding="utf-8")
    code, out = _lcad(tmp_path, "inspect", str(bad))
    assert code == 1 and out["ok"] is False and out["error"]["code"] == "invalid_arg"

    # Encrypted PDF -> InvalidArgument
    enc = tmp_path / "encrypted.pdf"
    doc = pymupdf.open()
    doc.new_page(width=400, height=300)
    doc.save(
        str(enc),
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        user_pw="secret",
        owner_pw="owner",
    )
    doc.close()
    with pytest.raises(InvalidArgument, match="加密"):
        inspectpdf.inspect(enc, tmp_dir=tmp_path / "enc_out")
    code, out = _lcad(tmp_path, "inspect", str(enc))
    assert code == 1 and out["ok"] is False and out["error"]["code"] == "invalid_arg"

    # Unsupported suffix -> InvalidArgument with candidates ['.dxf', '.pdf']
    txt = tmp_path / "notes.txt"
    txt.write_text("hello", encoding="utf-8")
    code, out = _lcad(tmp_path, "inspect", str(txt))
    assert code == 1 and out["ok"] is False and out["error"]["code"] == "invalid_arg"
    assert set(out["error"]["candidates"]) == {".dxf", ".pdf"}

    # Uppercase .PDF suffix works
    upper = _make_engineering_pdf(tmp_path / "UPPER.PDF")
    code, out = _lcad(tmp_path, "inspect", str(upper))
    assert code == 0 and out["ok"] is True

    # Missing PDF directly raises NotFound
    with pytest.raises(NotFound):
        inspectpdf.inspect(tmp_path / "nope.pdf")

    # --help mentions both DXF and PDF
    code, out = _lcad(tmp_path, "--help")
    assert (
        code == 0
        and "x.pdf" in out["commands"]["inspect"]
        and "x.dxf" in out["commands"]["inspect"]
    )
