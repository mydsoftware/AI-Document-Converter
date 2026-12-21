"""تحلیل ساختار PDF برای تبدیل وفادار به Word.

این ماژول داده‌های صفحه را مستقل از موتور خروجی DOCX استخراج می‌کند.
مختصات به point و با مبدأ گوشه بالا-چپ صفحه ذخیره می‌شوند.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any
import json


@dataclass(frozen=True)
class PDFLayoutOptions:
    """تنظیمات استخراج ساختار و پیش‌نمایش."""
    dpi: int = 144
    render_previews: bool = True
    extract_images: bool = True
    detect_tables: bool = True


class PDFLayoutAnalyzer:
    """استخراج بلوک‌های متن، تصاویر، عناصر برداری و جدول‌های PDF."""

    def analyze(
        self,
        source: str | Path,
        output_dir: str | Path | None = None,
        options: PDFLayoutOptions | None = None,
    ) -> dict[str, Any]:
        source_path = Path(source)
        if not source_path.is_file():
            raise FileNotFoundError(f"فایل PDF پیدا نشد: {source_path}")
        if source_path.suffix.lower() != ".pdf":
            raise ValueError("فایل ورودی باید PDF باشد.")

        try:
            import fitz
        except ImportError as exc:
            raise RuntimeError(
                "برای تحلیل ساختار PDF، وابستگی PyMuPDF را نصب کنید: pip install -e '.[pdf]'"
            ) from exc

        config = options or PDFLayoutOptions()
        if not 36 <= config.dpi <= 600:
            raise ValueError("مقدار DPI باید بین 36 و 600 باشد.")

        root = Path(output_dir) if output_dir is not None else None
        assets_dir = root / "assets" if root else None
        pages_dir = root / "pages" if root and config.render_previews else None
        if assets_dir:
            assets_dir.mkdir(parents=True, exist_ok=True)
        if pages_dir:
            pages_dir.mkdir(parents=True, exist_ok=True)

        pages: list[dict[str, Any]] = []
        page_types: list[str] = []
        document = fitz.open(str(source_path))
        try:
            for index, page in enumerate(document):
                page_number = index + 1
                text_blocks = self._text_blocks(page)
                images = self._images(document, page, page_number, assets_dir) if config.extract_images else []
                drawings = self._drawings(page)
                tables = self._tables(page) if config.detect_tables else []
                page_type, metrics = self._classify(
                    text_blocks, images, float(page.rect.width * page.rect.height)
                )
                page_types.append(page_type)

                preview = None
                if pages_dir:
                    preview_name = f"page_{page_number:03d}.png"
                    page.get_pixmap(dpi=config.dpi, alpha=False).save(str(pages_dir / preview_name))
                    preview = f"pages/{preview_name}"

                pages.append({
                    "page_number": page_number,
                    "page_size_pt": {
                        "width": round(float(page.rect.width), 3),
                        "height": round(float(page.rect.height), 3),
                    },
                    "rotation": int(page.rotation),
                    "page_type": page_type,
                    "metrics": metrics,
                    "text_blocks": text_blocks,
                    "images": images,
                    "drawings": drawings,
                    "tables": tables,
                    "preview": preview,
                })

            if page_types and all(item == "digital" for item in page_types):
                document_type = "digital"
            elif page_types and all(item == "scanned" for item in page_types):
                document_type = "scanned"
            elif any(item in {"digital", "scanned", "mixed"} for item in page_types):
                document_type = "mixed"
            else:
                document_type = "unknown"

            metadata = {
                key: value for key, value in (document.metadata or {}).items()
                if value not in (None, "")
            }
            return {
                "schema_version": "1.0",
                "source_file": source_path.name,
                "metadata": metadata,
                "page_count": len(document),
                "document_type": document_type,
                "classification_note": (
                    "تشخیص نوع صفحه تقریبی است؛ برای صفحات اسکن‌شده در فاز OCR باید نتیجه اعتبارسنجی شود."
                ),
                "coordinate_system": {
                    "unit": "point",
                    "origin": "top-left",
                    "bbox_order": ["x0", "y0", "x1", "y1"],
                },
                "pages": pages,
            }
        finally:
            document.close()

    @staticmethod
    def _text_blocks(page: Any) -> list[dict[str, Any]]:
        output: list[dict[str, Any]] = []
        data = page.get_text("dict", sort=False)
        for block_index, block in enumerate(data.get("blocks", [])):
            if block.get("type") != 0:
                continue
            lines = []
            block_text = []
            for line_index, line in enumerate(block.get("lines", [])):
                spans = []
                line_text = []
                for span in line.get("spans", []):
                    value = span.get("text", "")
                    line_text.append(value)
                    spans.append({
                        "text": value,
                        "bbox": [round(float(v), 3) for v in span.get("bbox", [])],
                        "origin": [round(float(v), 3) for v in span.get("origin", [])],
                        "font": span.get("font"),
                        "size": round(float(span.get("size", 0)), 3),
                        "flags": int(span.get("flags", 0)),
                        "color": span.get("color"),
                    })
                value = "".join(line_text)
                block_text.append(value)
                lines.append({
                    "line_index": line_index,
                    "bbox": [round(float(v), 3) for v in line.get("bbox", [])],
                    "direction": [round(float(v), 4) for v in line.get("dir", (1, 0))],
                    "text": value,
                    "spans": spans,
                })
            text = "\n".join(block_text)
            output.append({
                "block_index": block_index,
                "bbox": [round(float(v), 3) for v in block.get("bbox", [])],
                "text": text,
                "char_count": len(text),
                "lines": lines,
            })
        return output

    @staticmethod
    def _images(document: Any, page: Any, page_number: int, assets_dir: Path | None) -> list[dict[str, Any]]:
        output = []
        for image_index, info in enumerate(page.get_images(full=True)):
            xref = int(info[0])
            item: dict[str, Any] = {
                "image_index": image_index,
                "xref": xref,
                "placements": [
                    [round(float(v), 3) for v in rect]
                    for rect in page.get_image_rects(xref)
                ],
            }
            if assets_dir is not None:
                try:
                    extracted = document.extract_image(xref)
                    payload = extracted["image"]
                    digest = sha256(payload).hexdigest()[:12]
                    extension = extracted.get("ext", "bin")
                    filename = f"page_{page_number:03d}_image_{image_index:03d}_{digest}.{extension}"
                    (assets_dir / filename).write_bytes(payload)
                    item.update({
                        "file": f"assets/{filename}",
                        "width_px": extracted.get("width"),
                        "height_px": extracted.get("height"),
                        "extension": extension,
                    })
                except Exception as exc:
                    item["extraction_warning"] = str(exc)
            output.append(item)
        return output

    @staticmethod
    def _drawings(page: Any) -> dict[str, Any]:
        try:
            drawings = page.get_drawings()
            return {
                "count": len(drawings),
                "items": [
                    {
                        "index": index,
                        "type": drawing.get("type"),
                        "rect": (
                            [round(float(v), 3) for v in drawing["rect"]]
                            if drawing.get("rect") is not None else None
                        ),
                        "item_count": len(drawing.get("items", [])),
                        "fill": drawing.get("fill"),
                        "color": drawing.get("color"),
                        "width": drawing.get("width"),
                    }
                    for index, drawing in enumerate(drawings)
                ],
            }
        except Exception as exc:
            return {"count": 0, "items": [], "warning": str(exc)}

    @staticmethod
    def _tables(page: Any) -> list[dict[str, Any]]:
        if not hasattr(page, "find_tables"):
            return []
        try:
            finder = page.find_tables()
            tables = []
            for index, table in enumerate(finder.tables):
                cells = table.extract()
                tables.append({
                    "table_index": index,
                    "bbox": [round(float(v), 3) for v in table.bbox],
                    "row_count": len(cells),
                    "column_count": max((len(row) for row in cells), default=0),
                    "cells": cells,
                })
            return tables
        except Exception as exc:
            return [{"warning": f"تشخیص جدول ناموفق بود: {exc}"}]

    @staticmethod
    def _classify(
        text_blocks: list[dict[str, Any]],
        images: list[dict[str, Any]],
        page_area: float,
    ) -> tuple[str, dict[str, Any]]:
        characters = sum(block["char_count"] for block in text_blocks)
        image_area = 0.0
        for image in images:
            for x0, y0, x1, y1 in image.get("placements", []):
                image_area += max(0.0, x1 - x0) * max(0.0, y1 - y0)
        coverage = min(1.0, image_area / page_area) if page_area else 0.0

        if characters < 20 and coverage >= 0.35:
            page_type = "scanned"
        elif characters >= 20 and coverage >= 0.35:
            page_type = "mixed"
        elif characters >= 20:
            page_type = "digital"
        else:
            page_type = "unknown"

        return page_type, {
            "text_characters": characters,
            "image_coverage_estimate": round(coverage, 4),
        }


def write_analysis_report(report: dict[str, Any], output_dir: str | Path) -> Path:
    """گزارش تحلیل را با UTF-8 و حفظ متن فارسی ذخیره می‌کند."""
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    report_path = destination / "report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report_path
