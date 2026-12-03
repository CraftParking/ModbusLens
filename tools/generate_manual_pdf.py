#!/usr/bin/env python3
"""Generate docs/ModbusLens-Manual.pdf from the in-app documentation.

The DOCS list in gui/widgets/documentation_dialog.py is the single source of
truth for the manual (the website article bodies are byte-identical copies of
it, enforced by tests/test_documentation.py). This tool renders that same
content to a single PDF, so all three formats ship the same words:

  - in-app dialog (QTextBrowser)
  - website (docs/documentation.html)
  - printable PDF (docs/ModbusLens-Manual.pdf)

Chapters are printed in DOCS order, each starting on a new page, with the SVG
diagrams pre-rendered to PNG at 2x (QTextDocument's rich-text engine does not
load SVG images itself, so the images are rasterized exactly like the in-app
dialog's _diagram_image helper does).

Run from the repository root (offscreen, no window is shown):
  QT_QPA_PLATFORM=offscreen python3 tools/generate_manual_pdf.py

If the sandbox/host has no system fonts, point Qt at a TTF directory first,
e.g. QT_QPA_FONTDIR=/usr/share/fonts/truetype/dejavu.
"""
import os
import re
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui"), os.path.join(_ROOT, "gui/widgets"),
                os.path.join(_ROOT, "tools", "table_bench")]

from PySide6.QtCore import QMarginsF, QSize, QUrl
from PySide6.QtGui import (QColor, QImage, QPageSize, QPainter, QPdfWriter,
                           QTextBlockFormat, QTextCursor, QTextDocument, QTextFormat)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

OUT_PATH = os.path.join(_ROOT, "docs", "ModbusLens-Manual.pdf")
DOCS_DIR = os.path.join(_ROOT, "docs")
MAX_IMG_PX = 640  # A4 content width at ~96 dpi with 20 mm side margins


def _load_docs():
    from documentation_dialog import DOCS
    main = os.path.join(_ROOT, "gui", "main_window.py")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', open(main, encoding="utf-8").read())
    return (m.group(1) if m else "unknown"), list(DOCS)


def _svg_to_png(path, tmpdir, counter):
    renderer = QSvgRenderer(path)
    if not renderer.isValid():
        return None
    size = renderer.defaultSize()
    if not size.isValid() or size.isEmpty():
        size = QSize(800, 500)
    width = min(size.width() * 2, MAX_IMG_PX * 2)
    height = int(size.height() * (width / size.width()))
    image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    image.fill(QColor(255, 255, 255, 0))
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    counter[0] += 1
    png = os.path.join(tmpdir, "diagram-%03d.png" % counter[0])
    if not image.save(png, "PNG"):
        return None
    return png


def _prepare_html(html, tmpdir, counter):
    def sub(match):
        src = match.group(2)
        path = os.path.join(DOCS_DIR, src)
        if not os.path.isfile(path):
            return match.group(0)
        if path.lower().endswith(".svg"):
            png = _svg_to_png(path, tmpdir, counter)
            if png:
                return match.group(0).replace(src, png)
        return match.group(0).replace(src, path)
    return re.sub(r'(<img\s[^>]*src=")([^"]+)(")', sub, html)


def _page_break():
    fmt = QTextBlockFormat()
    fmt.setPageBreakPolicy(QTextFormat.PageBreak_AlwaysBefore)
    return fmt


def main():
    app = QApplication.instance() or QApplication([])
    version, docs = _load_docs()

    writer = QPdfWriter(OUT_PATH)
    writer.setPageSize(QPageSize(QPageSize.A4))
    writer.setPageMargins(QMarginsF(20, 18, 20, 18))
    writer.setTitle("ModbusLens %s - User Manual" % version)
    writer.setCreator("ModbusLens tools/generate_manual_pdf.py")

    with tempfile.TemporaryDirectory(prefix="mbl_pdf_") as tmpdir:
        doc = QTextDocument()
        doc.setDocumentMargin(0)
        doc.setBaseUrl(QUrl.fromLocalFile(DOCS_DIR + os.sep))
        doc.setDefaultStyleSheet(
            "h1 { font-size: 22pt; font-weight: 600; }"
            "h2 { font-size: 20pt; font-weight: 600; }"
            "h3 { font-size: 13pt; font-weight: 600; }"
            "h4 { font-size: 11pt; font-weight: 600; }"
            "code, pre { font-family: 'DejaVu Sans Mono', monospace; }"
            "td, th { padding: 2px 6px; }")
        counter = [0]
        cursor = QTextCursor(doc)

        cursor.insertHtml(
            "<br><br><br><br><br>"
            '<h1 align="center">ModbusLens</h1>'
            '<h2 align="center">User Manual</h2>'
            '<p align="center">Version %s</p>'
            '<p align="center">The same manual the app shows under Help &gt; Documentation,<br>'
            'also available at '
            '<a href="https://craftparking.github.io/ModbusLens/documentation.html">'
            'craftparking.github.io/ModbusLens</a>.</p>' % version)

        cursor.insertBlock(_page_break())
        cursor.insertHtml("<h1>Contents</h1><ol>%s</ol>"
                          % "".join("<li>%s</li>" % title for title, _ in docs))

        for title, html in docs:
            cursor.insertBlock(_page_break())
            cursor.insertHtml(_prepare_html(html, tmpdir, counter))

        doc.print_(writer)

    from PySide6.QtPdf import QPdfDocument
    check = QPdfDocument()
    check.load(OUT_PATH)
    size = os.path.getsize(OUT_PATH)
    print("OK: %s - %d pages, %.1f MB" % (os.path.relpath(OUT_PATH, _ROOT),
                                          check.pageCount(), size / 1e6))


if __name__ == "__main__":
    main()
