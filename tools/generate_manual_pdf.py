#!/usr/bin/env python3
"""Generate docs/ModbusLens-Manual.pdf from the in-app documentation.

The DOCS list in gui/widgets/documentation_dialog.py is the single source of
truth for the manual (the website article bodies are byte-identical copies of
it, enforced by tests/test_documentation.py). This tool renders that same
content to a single PDF, so all three formats ship the same words:

  - in-app dialog (QTextBrowser)
  - website (docs/documentation.html)
  - printable PDF (docs/ModbusLens-Manual.pdf)

Layout: a cover page with version and date, a table of contents with real
page numbers, running headers and footers on every content page, and one
chapter per page group. The SVG diagrams are pre-rendered to PNG at 2x and
screenshots pass through as-is.

Because every chapter starts on a fresh page, each unit's page count is
independent: the tool lays out cover, TOC and every chapter in its own
QTextDocument at the final page size, sums the counts for the TOC numbers,
then draws page by page onto the QPdfWriter.

Run from the repository root (offscreen, no window is shown):
  QT_QPA_PLATFORM=offscreen python3 tools/generate_manual_pdf.py

If the sandbox/host has no system fonts, point Qt at a TTF directory first,
e.g. QT_QPA_FONTDIR=/usr/share/fonts/truetype/dejavu.
"""
import datetime
import os
import re
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui"), os.path.join(_ROOT, "gui/widgets"),
                os.path.join(_ROOT, "tools", "table_bench")]

from PySide6.QtCore import QMarginsF, QRectF, QSize, QSizeF, Qt, QUrl
from PySide6.QtGui import (QColor, QFont, QImage, QPageLayout, QPageSize, QPainter,
                           QPdfWriter, QTextDocument)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

OUT_PATH = os.path.join(_ROOT, "docs", "ModbusLens-Manual.pdf")
DOCS_DIR = os.path.join(_ROOT, "docs")
MAX_IMG_PX = 640   # A4 content width at ~96 dpi with 20 mm side margins
MAX_SHOT_PX = 800  # screenshots keep a bit more detail than the display width
MAX_PDF_MB = 5.0
MAX_IMG_H = 700     # tallest figure on a page (the printable band is about 960 px)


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
    width = min(size.width(), MAX_IMG_PX)
    height = int(size.height() * (width / size.width()))
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(QColor(255, 255, 255))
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
        # match is the whole <img ...> tag (attribute values may contain ">"), so the width and
        # height that come after src are rewritten as well
        src = re.search(r'src="([^"]+)"', match.group(0)).group(1)
        path = os.path.join(DOCS_DIR, src)
        if not os.path.isfile(path):
            return match.group(0)
        if path.lower().endswith(".svg"):
            png = _svg_to_png(path, tmpdir, counter)
            if png:
                out = match.group(0).replace(src, png)
            else:
                out = match.group(0)
        else:
            # Strip alpha (an SMask per image bloats the PDF several-fold) and
            # cap the pixel width: the page shows images at 640 px, so 2x is
            # already plenty of resolution.
            image = QImage(path)
            if not image.isNull():
                if image.hasAlphaChannel():
                    image = image.convertToFormat(QImage.Format_RGB32)
                if image.width() > MAX_SHOT_PX:
                    image = image.scaledToWidth(MAX_SHOT_PX, Qt.SmoothTransformation)
                counter[0] += 1          # every image gets its own file: chapters are laid out later
                flat = os.path.join(tmpdir, "img-%03d.png" % counter[0])
                image.setDotsPerMeterX(3780)     # one density for every picture (96 dpi), whatever the source says
                image.setDotsPerMeterY(3780)
                if image.save(flat, "PNG"):
                    out = match.group(0).replace(src, flat)
                else:
                    out = match.group(0).replace(src, path)
            else:
                out = match.group(0).replace(src, path)
        # A4 content width fits 640 px: show every picture at most that wide and at most one
        # page-fraction tall, with both sizes given so the page layout never has to guess.
        shown = re.search(r'src="([^"]+)"', out).group(1)
        probe = QImage(shown)
        width, height = MAX_IMG_PX, None
        if not probe.isNull() and probe.width():
            height = probe.height() * width / probe.width()
            if height > MAX_IMG_H:                      # tall dialogs: shrink to fit one page
                width, height = width * MAX_IMG_H / height, MAX_IMG_H
        out = re.sub(r'\s(width|height)="\d+"', '', out)
        dims = ' width="%d"' % width + (' height="%d"' % height if height else '')
        return out.replace('<img ', '<img' + dims + ' ', 1)
    return re.sub(r'<img\s(?:[^>"]|"[^"]*")*>', sub, html)


def _new_doc(page_size, stylesheet, base_url):
    doc = QTextDocument()
    doc.setDefaultFont(QFont("DejaVu Sans", 10))
    doc.setDocumentMargin(0)
    doc.setPageSize(QSizeF(page_size))
    doc.setDefaultStyleSheet(stylesheet)
    doc.setBaseUrl(QUrl.fromLocalFile(base_url))
    return doc


def _doc_pages(doc):
    return max(1, doc.documentLayout().pageCount())


def _cover_html(version):
    return (
        "<br><br><br><br><br><br>"
        '<h1 align="center" style="font-size: 34pt;">ModbusLens</h1>'
        '<h2 align="center" style="font-size: 20pt;">User Manual</h2>'
        '<p align="center" style="font-size: 13pt;">Version %s</p>'
        '<p align="center" style="font-size: 11pt;">%s</p>'
        "<br><br>"
        '<p align="center">The same manual the app shows under Help &gt; Documentation,<br>'
        "also available at "
        '<a href="https://craftparking.github.io/ModbusLens/documentation.html">'
        "craftparking.github.io/ModbusLens</a>.</p>"
        "<br><br>"
        '<p align="center" style="color: #666666;">Covers the protocol basics, every tab and dialog,'
        "<br>tutorials, how-to guides and the reference appendices.</p>"
        % (version, datetime.date.today().strftime("%B %d, %Y")))


def _toc_html(titles, pages):
    rows = []
    for title, page in zip(titles, pages):
        shown = "%d" % page if page else "&nbsp;"
        rows.append('<tr><td>%s</td><td align="right" width="40">%s</td></tr>' % (title, shown))
    return ("<h1>Contents</h1>"
            '<table width="100%%" cellspacing="0" cellpadding="2">%s</table>' % "".join(rows))


def main():
    app = QApplication.instance() or QApplication([])
    version, docs = _load_docs()

    writer = QPdfWriter(OUT_PATH)
    writer.setPageSize(QPageSize(QPageSize.A4))
    writer.setPageMargins(QMarginsF(20, 18, 20, 18))
    writer.setResolution(96)
    writer.setTitle("ModbusLens %s - User Manual" % version)
    writer.setCreator("ModbusLens tools/generate_manual_pdf.py")
    # Page geometry in the painter's device pixels (96 dpi): A4 minus the 20/18 mm
    # margins, i.e. exactly the printable band each page's text is laid out into.
    a4 = QPageSize(QPageSize.A4).rect(QPageSize.Unit.Point)
    scale = 96.0 / 72.0
    margins = writer.pageLayout().margins(QPageLayout.Unit.Point)
    band = QRectF(0, 0,
                  (a4.width() - margins.left() - margins.right()) * scale,
                  (a4.height() - margins.top() - margins.bottom()) * scale)
    page_size = QSize(int(band.width()), int(band.height()))

    stylesheet = ("h2 { font-size: 20pt; font-weight: 600; }"
                  "h3 { font-size: 13pt; font-weight: 600; }"
                  "h4 { font-size: 11pt; font-weight: 600; }"
                  "code, pre { font-family: 'DejaVu Sans Mono', monospace; }"
                  "td, th { padding: 2px 6px; }")

    with tempfile.TemporaryDirectory(prefix="mbl_pdf_") as tmpdir:
        counter = [0]
        titles = [t for t, _ in docs]

        cover = _new_doc(page_size, stylesheet, DOCS_DIR + os.sep)
        cover.setHtml(_cover_html(version))
        cover_pages = _doc_pages(cover)

        def make_chapter_doc(html):
            d = _new_doc(page_size, stylesheet, DOCS_DIR + os.sep)
            d.setHtml(_prepare_html(html, tmpdir, counter))
            return d

        chapter_docs = [make_chapter_doc(html) for _, html in docs]
        chapter_counts = [_doc_pages(d) for d in chapter_docs]

        def build_toc(pages):
            toc = _new_doc(page_size, stylesheet, DOCS_DIR + os.sep)
            toc.setHtml(_toc_html(titles, pages))
            return toc, _doc_pages(toc)

        toc, toc_count = build_toc([0] * len(titles))

        def chapter_starts():
            starts = []
            next_page = cover_pages + toc_count + 1
            for count in chapter_counts:
                starts.append(next_page)
                next_page += count
            return starts

        starts = chapter_starts()
        toc, new_count = build_toc(starts)
        if new_count != toc_count:
            toc_count = new_count
            starts = chapter_starts()
            toc, new_count = build_toc(starts)
        assert new_count == toc_count, "TOC page count not stable"
        toc_count = new_count

        total = cover_pages + toc_count + sum(chapter_counts)
        painter = QPainter(writer)
        try:
            page_no = [1]

            def draw_chrome(header_label):
                if page_no[0] > cover_pages:
                    painter.save()
                    painter.setPen(QColor("#8a8a8a"))
                    painter.setFont(QFont("DejaVu Sans", 7))
                    top = QRectF(band.left(), band.top() - 16, band.width(), 14)
                    painter.drawText(top, Qt.AlignLeft, "ModbusLens User Manual")
                    if header_label:
                        painter.drawText(top, Qt.AlignRight, header_label)
                    bottom = QRectF(band.left(), band.bottom() + 2, band.width(), 14)
                    painter.drawText(bottom, Qt.AlignCenter, "Page %d" % page_no[0])
                    painter.restore()
                page_no[0] += 1

            def draw_unit(doc, npages, header_label):
                for p in range(npages):
                    painter.save()
                    painter.setClipRect(band)
                    painter.translate(0, -p * band.height())
                    # The rect argument makes the layout itself cull blocks
                    # outside this page band; without it every page re-emits
                    # the whole unit's text and the PDF bloats ~10x.
                    doc.drawContents(painter,
                                     QRectF(0, p * band.height(), band.width(), band.height()))
                    painter.restore()
                    draw_chrome(header_label)
                    if page_no[0] <= total:
                        writer.newPage()

            draw_unit(cover, cover_pages, "")
            draw_unit(toc, toc_count, "")
            for doc, title in zip(chapter_docs, titles):
                draw_unit(doc, _doc_pages(doc), title)
        finally:
            painter.end()

    from PySide6.QtPdf import QPdfDocument
    check = QPdfDocument()
    check.load(OUT_PATH)
    size = os.path.getsize(OUT_PATH)
    print("OK: %s - %d pages, %.2f MB (chapters: %d)" % (
        os.path.relpath(OUT_PATH, _ROOT), check.pageCount(), size / 1e6, len(docs)))
    if check.pageCount() != total:
        print("WARNING: expected %d pages but wrote %d" % (total, check.pageCount()))
    if size > MAX_PDF_MB * 1e6:
        print("WARNING: PDF is larger than %.1f MB" % MAX_PDF_MB)


if __name__ == "__main__":
    main()
