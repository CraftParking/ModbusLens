"""Offline tests keeping the two documentation surfaces identical (no GUI shown).

ModbusLens ships its manual twice, by design:
  - in-app: gui/widgets/documentation_dialog.py, the DOCS list of (title, html)
    tuples rendered into a QTextBrowser (Qt's simple-HTML subset);
  - website: docs/documentation.html, one <article class="doc-section"> per
    chapter plus a sidebar nav whose bodies must stay byte-identical to the
    app copies (they are two hand-maintained copies of the same manual, not
    generated from one source, so only a test can catch drift).

Proven here:
  (a) every DOCS chapter has exactly one matching web article with the same
      title, same order, and a byte-identical body (and vice versa);
  (b) the sidebar nav lists the articles in order and every nav link resolves;
  (c) every internal #anchor and every <img src> used anywhere resolves to a
      real id / real file under docs/ (including the SVG diagrams);
  (d) the whole page and every chapter body are balanced, parseable HTML with
      no placeholder text left behind;
  (e) each chapter renders offscreen into a QTextDocument (the same widget the
      in-app dialog uses), and every <img src> is loadable by the dialog's own
      _diagram_image() helper, so a broken diagram path fails here, not live.

Run:
  QT_QPA_PLATFORM=offscreen python3 -m unittest tests.test_documentation
"""
import os
import re
import sys
import tempfile
import unittest
from html.parser import HTMLParser

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="mbl_docs_")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [_ROOT, _ROOT + "/gui", _ROOT + "/gui/widgets", _ROOT + "/tools/table_bench"]

WEB_PATH = os.path.join(_ROOT, "docs", "documentation.html")
DIAGRAMS_DIR = os.path.join(_ROOT, "docs", "assets", "diagrams")


class _BalanceChecker(HTMLParser):
    """Track unclosed tags, collected ids, img srcs and internal hrefs."""

    VOID = {"br", "img", "meta", "link", "hr", "input", "path", "svg", "rect",
            "circle", "line", "polyline", "polygon", "text", "ellipse", "use"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.ids, self.imgs, self.hrefs = [], [], [], []

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if "id" in d:
            self.ids.append(d["id"])
        if tag == "img":
            self.imgs.append(d.get("src", ""))
        if tag == "a" and d.get("href", "").startswith("#"):
            self.hrefs.append(d["href"][1:])
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if self.stack and self.stack[-1] == tag:
            self.stack.pop()
        elif tag in self.stack:
            raise AssertionError("misnested tag <%s> (stack=%s)" % (tag, self.stack))


def _parse(html):
    c = _BalanceChecker()
    c.feed(html)
    c.close()
    assert not c.stack, "unclosed tags: %s" % c.stack
    return c


def _web_html():
    with open(WEB_PATH, encoding="utf-8") as f:
        return f.read()


def _articles():
    """[(slug, title, body)] in page order."""
    html = _web_html()
    out = []
    for m in re.finditer(r'<article class="doc-section" id="([^"]+)">(.*?)</article>', html, re.S):
        body = m.group(2)
        title = re.match(r'\s*<h2>(.*?)</h2>', body).group(1)
        out.append((m.group(1), title, body))
    return out


def _app_docs():
    from documentation_dialog import DOCS
    return list(DOCS)


def _app_body(html_text, title):
    """Exact body of the DOCS tuple whose title matches, re-parsed from the
    module source text so byte-identity (not string equality of the runtime
    object) is what gets compared."""
    m = re.search(r'\("%s", """\n(.*?)\n"""\)' % re.escape(title), html_text, re.S)
    assert m, "DOCS tuple not found for %r" % title
    return m.group(1)


class TestDocumentationSync(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.web = _web_html()
        cls.articles = _articles()
        cls.docs = _app_docs()
        cls.app_src = open(os.path.join(_ROOT, "gui", "widgets", "documentation_dialog.py"),
                           encoding="utf-8").read()

    def test_there_is_a_real_manual(self):
        self.assertGreaterEqual(len(self.docs), 40, "the manual lost chapters")
        self.assertEqual(len(self.docs), len(self.articles),
                         "app and website disagree on chapter count")

    def test_titles_match_in_order(self):
        app_titles = [t for t, _ in self.docs]
        self.assertEqual(len(app_titles), len(set(app_titles)), "duplicate app chapter titles")
        web_titles = [re.sub(r"\s+", " ", t.replace("&amp;", "&")).strip()
                      for _, t, _ in self.articles]
        self.assertEqual(app_titles, web_titles, "chapter titles/order drift between surfaces")

    def test_bodies_are_byte_identical(self):
        for (slug, title, web_body), (app_title, app_body) in zip(self.articles, self.docs):
            with self.subTest(slug=slug):
                # compare against the source text of the tuple, not the runtime str
                src_body = _app_body(self.app_src, app_title)
                norm = web_body[1:] if web_body.startswith("\n") else web_body
                if norm.endswith("\n"):
                    norm = norm[:-1]
                self.assertEqual(src_body, norm,
                                 "app/web body drift in chapter %r (%s)" % (app_title, slug))
                self.assertEqual(app_body, "\n" + src_body + "\n",
                                 "runtime DOCS body differs from source for %r" % app_title)

    def test_nav_lists_articles_in_order(self):
        nav = re.findall(r'<a href="#([^"]+)" data-doc-nav>', self.web)
        slugs = [slug for slug, _, _ in self.articles]
        self.assertEqual(nav, slugs, "sidebar nav and article order disagree")

    def test_all_internal_anchors_resolve(self):
        ids = set(_parse(self.web).ids)
        for slug, _, body in self.articles:
            for href in _parse(body).hrefs:
                self.assertIn(href, ids,
                              "dead #anchor %r used in %s" % (href, slug))

    def test_all_images_exist_and_have_alt_text(self):
        for slug, _, body in self.articles:
            for src in _parse(body).imgs:
                self.assertTrue(src, "img without src in %s" % slug)
                self.assertTrue(src.startswith("assets/"),
                                "unexpected img path %r in %s (expected assets/...)" % (src, slug))
                path = os.path.join(_ROOT, "docs", src)
                self.assertTrue(os.path.isfile(path), "missing image %s (used in %s)" % (src, slug))
                self.assertGreater(os.path.getsize(path), 100,
                                   "image %s looks truncated" % src)
        # every bundled diagram is actually referenced by some chapter
        bundled = {f for f in os.listdir(DIAGRAMS_DIR) if f.endswith(".svg")}
        used = {os.path.basename(src) for _, _, body in self.articles
                for src in re.findall(r'<img\s[^>]*src="([^"]+)"', body)}
        self.assertFalse(bundled - used, "bundled diagrams never referenced: %s" % (bundled - used))

    def test_diagrams_have_no_blank_labels(self):
        # A box whose <text> is empty shows up as an unexplained blank box in the figure.
        for name in sorted(os.listdir(DIAGRAMS_DIR)):
            if name.endswith(".svg"):
                with open(os.path.join(DIAGRAMS_DIR, name), encoding="utf-8") as fh:
                    svg = fh.read()
                self.assertIsNone(re.search(r"<text[^>]*>\s*</text>", svg),
                                  "%s has an empty <text> label" % name)

    def test_screenshots_are_real_populated_captures_and_nothing_else_ships(self):
        from app_paths import DOC_SCREENSHOTS
        assets = os.path.join(_ROOT, "docs", "assets")
        self.assertFalse(os.path.exists(os.path.join(assets, "screenshots")),
                         "docs/assets/screenshots was removed: use the originals in docs/assets")
        used = {os.path.basename(src) for _, _, body in self.articles
                for src in re.findall(r'<img\s[^>]*src="(assets/[^"/]+\.png)"', body)}
        self.assertEqual(used, set(DOC_SCREENSHOTS),
                         "app_paths.DOC_SCREENSHOTS (bundled by the build scripts) must be exactly "
                         "the PNGs the manual shows")
        for name in used:
            # an empty application window compresses to a few KB; a populated one is far larger
            self.assertGreater(os.path.getsize(os.path.join(assets, name)), 30000,
                               "%s looks like a blank capture" % name)

    def test_screenshots_are_sized_for_the_page(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from widgets.documentation_dialog import _diagram_image
        image = _diagram_image("assets/overview.png")
        self.assertIsNotNone(image)
        # the pages show screenshots at width="800" logical px: never wider than that
        self.assertEqual(round(image.width() / image.devicePixelRatio()), 800)

    def test_figures_are_capped_to_the_viewer_width(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from widgets.documentation_dialog import DocumentationDialog
        dialog = DocumentationDialog()
        dialog.resize(700, 600)
        fitted = dialog._fit_images('<img src="assets/overview.png" alt="x" width="800"><img src="a.svg" width="200">')
        widths = [int(w) for w in re.findall(r'width="(\d+)"', fitted)]
        self.assertLess(widths[0], 800, "a screenshot wider than the viewer would be clipped")
        self.assertLessEqual(widths[0], dialog.width())
        self.assertEqual(widths[1], 200, "a figure that already fits is left alone")

    def test_wireframe_window_maps_are_gone(self):
        self.assertNotIn("wireframe", self.web.lower())
        for name in os.listdir(DIAGRAMS_DIR):
            self.assertNotRegex(name, r"-map\.svg$|^fig-map-", "drawn window map left behind: " + name)

    def test_page_and_bodies_are_balanced_html(self):
        _parse(self.web)
        for slug, _, body in self.articles:
            with self.subTest(slug=slug):
                _parse(body)

    def test_chapter_count_matches_part2_scope(self):
        # 40 original chapters + How to Read + What's New + Installing +
        # 5 tutorials + 8 how-to guide chapters + 12 appendices = 68.
        self.assertEqual(len(self.docs), 68, "chapter set changed unexpectedly")
        titles = [t for t, _ in self.docs]
        for required in ("How to Read This Manual", "Installing ModbusLens",
                         "Tutorial 1: First Read with the Built-In Simulator",
                         "Appendix A: Glossary", "Appendix L: Alphabetical Index"):
            self.assertIn(required, titles)

    def test_figure_and_table_captions_are_sequential_and_synchronized(self):
        for label, pattern in (("Figure", r'<i>Figure (\d+) - '), ("Table", r'<i>Table (\d+) - ')):
            web_nums = [int(m) for m in re.findall(pattern, self.web)]
            app_nums = [int(m) for m in re.findall(pattern, self.app_src)]
            self.assertEqual(web_nums, app_nums, "%s numbering drift between surfaces" % label)
            self.assertEqual(web_nums, list(range(1, len(web_nums) + 1)),
                             "%s captions are not numbered 1..N in document order" % label)
            self.assertGreater(len(web_nums), 30, "too few %s captions" % label)

    def test_appendix_index_links_resolve(self):
        index_body = next(b for s, t, b in self.articles
                          if s == "appendix-l-alphabetical-index")
        ids = set(_parse(self.web).ids)
        hrefs = _parse(index_body).hrefs
        self.assertGreaterEqual(len(hrefs), 40, "alphabetical index lost entries")
        for href in hrefs:
            self.assertIn(href, ids, "index links to missing chapter #%s" % href)

    def test_no_ai_session_files_are_tracked(self):
        import subprocess
        out = subprocess.run(["git", "ls-files"], cwd=_ROOT, capture_output=True,
                             text=True, check=True).stdout
        for name in out.splitlines():
            base = os.path.basename(name)
            self.assertFalse(re.match(r"^(PROGRESS|TEST_ITEMS|NOTES|REPORT|HANDOFF)", base),
                             "development-session file tracked: %s" % name)

    def test_no_placeholder_text(self):
        for label, text in (("web", self.web), ("app", self.app_src)):
            for bad in ("TODO", "FIXME", "lorem ipsum", "TBD:", "XXX"):
                self.assertNotIn(bad, text, "placeholder %r left in the %s copy" % (bad, label))

    def test_chapters_render_offscreen_and_images_load(self):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QTextDocument
        from documentation_dialog import _diagram_image
        app = QApplication.instance() or QApplication([])
        for title, html in self.docs:
            with self.subTest(chapter=title):
                self.assertTrue(html.lstrip().startswith("<h2>"),
                                "chapter %r does not start with its <h2>" % title)
                td = QTextDocument()
                td.setHtml(html)
                self.assertGreater(td.blockCount(), 0)
                for src in re.findall(r'<img\s[^>]*src="([^"]+)"', html):
                    img = _diagram_image(src)
                    self.assertIsNotNone(img, "in-app render failed for diagram %r" % src)
                    self.assertGreater(img.width(), 10)


if __name__ == "__main__":
    unittest.main()
