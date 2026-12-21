"""آزمون‌های تحلیل ساختار PDF."""
from pathlib import Path

import pytest

fitz = pytest.importorskip("fitz")

from ai_document_converter.pdf.layout_analyzer import PDFLayoutAnalyzer, PDFLayoutOptions


def _make_pdf(path: Path) -> None:
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((72, 90), "Persian PDF test / English text", fontsize=12)
    page.draw_rect(fitz.Rect(70, 120, 250, 180), color=(0, 0, 0), width=1)
    document.save(path)
    document.close()


def test_analyzer_extracts_text_geometry_and_drawings(tmp_path: Path) -> None:
    source = tmp_path / "sample.pdf"
    output = tmp_path / "analysis"
    _make_pdf(source)

    report = PDFLayoutAnalyzer().analyze(source, output)

    assert report["page_count"] == 1
    assert report["document_type"] == "digital"
    page = report["pages"][0]
    assert page["text_blocks"]
    assert "English text" in page["text_blocks"][0]["text"]
    assert page["text_blocks"][0]["bbox"][0] >= 0
    assert page["drawings"]["count"] >= 1
    assert (output / "report.json").exists() is False
    assert (output / "pages" / "page_001.png").exists()


def test_analyzer_rejects_non_pdf(tmp_path: Path) -> None:
    source = tmp_path / "sample.txt"
    source.write_text("not pdf", encoding="utf-8")
    with pytest.raises(ValueError):
        PDFLayoutAnalyzer().analyze(source)


def test_analyzer_rejects_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        PDFLayoutAnalyzer().analyze(tmp_path / "missing.pdf")


def test_dpi_validation(tmp_path: Path) -> None:
    source = tmp_path / "sample.pdf"
    _make_pdf(source)
    with pytest.raises(ValueError):
        PDFLayoutAnalyzer().analyze(source, options=PDFLayoutOptions(dpi=10))
