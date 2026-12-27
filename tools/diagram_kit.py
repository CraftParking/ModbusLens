"""Layout kit for the manual's concept diagrams (docs/assets/diagrams/*.svg).

The figures are NOT drawn with hand-typed coordinates. Each diagram is a small model
(rows of cells, a graph of nodes and edges, paragraphs, a timeline) and this module
computes every size from text measurements and every position from
those sizes: boxes grow to fit their text, paragraphs wrap at a maximum width, rows stack
with fixed padding and the canvas height is computed from the content.

Because the kit knows every rectangle, text box and line it emits, `Scene.verify()` can
assert the things a person would otherwise have to find by eye, and it raises on any of them:

  * every text lies inside the canvas and, when it belongs to a box, inside that box
    (for a diamond: all four text corners inside the diamond);
  * no two text boxes overlap;
  * no text partly overlaps a shape; a text that sits on a shape must be inside it;
  * no two shapes partly overlap (nesting is fine, crossing is not);
  * no connector crosses text, or crosses a box other than the two it connects.

Text is measured with a fixed width table of Verdana (the widest common sans-serif face, about the
same as DejaVu Sans), so the result holds in a browser whose fallback font is wide, and is identical
on every machine; it needs no GUI and no installed fonts.

Used by tools/build_diagrams.py (which regenerates the SVGs) and by
tests/test_diagram_geometry.py (which re-runs the checks on a fresh build).
"""
from __future__ import annotations

import math
from html import escape

W = 640                     # every figure is 640 px wide, like the pages that show them
FONT = "sans-serif"

# palette (matches the existing figures: light card that reads in the light and dark theme)
INK = "#33475b"
MUTED = "#5f6b76"
BLUE = "#4f77a3"
GREEN = "#3a7648"
RED = "#a23b3b"
AMBER = "#9a6a1c"
CARD = "#f7f7f7"
CARD_LINE = "#cccccc"
FILL = {"white": "#ffffff", "blue": "#edf2f9", "green": "#e9f3ec", "red": "#f8ecec", "amber": "#f8f0e0", "grey": "#f0f0f0"}
STROKE = {"white": "#8aa4c4", "blue": BLUE, "green": GREEN, "red": RED, "amber": AMBER, "grey": "#8a949e"}
TEXT_ON = {"white": INK, "blue": INK, "green": GREEN, "red": RED, "amber": AMBER, "grey": INK}

SAFETY = 1.02               # small margin on top of the table below

# Advance widths (1/1000 em) of Verdana, the widest of the sans-serif faces a reader is likely to
# get (DejaVu Sans, used by many Linux browsers, is about the same). Using one fixed table instead of
# the installed fonts makes the layout identical on every machine and in every test environment.
_W = {" ": 352, "!": 342, '"': 460, "#": 727, "$": 636, "%": 1002, "&": 757, "'": 275, "(": 454, ")": 454, "*": 500,
      "+": 726, ",": 364, "-": 363, ".": 364, "/": 600, ":": 454, ";": 454, "<": 726, "=": 726, ">": 726, "?": 548,
      "@": 1000, "[": 454, "]": 454, "_": 500, "|": 600, "~": 726, "^": 726}
_W.update({c: 636 for c in "0123456789"})
_W.update(dict(zip("abcdefghijklmnopqrstuvwxyz",
                   [601, 623, 521, 623, 596, 352, 623, 633, 274, 344, 592, 274, 973, 633, 607, 623, 623, 427, 521, 394, 633, 592, 818, 592, 592, 525])))
_W.update(dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                   [684, 686, 698, 770, 632, 575, 775, 752, 421, 455, 693, 557, 843, 748, 787, 603, 787, 695, 684, 616, 732, 684, 989, 685, 615, 685])))
_BOLD = 1.12


def text_width(text, size, bold=False):
    total = sum(_W.get(ch, 600) for ch in text) / 1000.0 * size
    return total * (_BOLD if bold else 1.0) * SAFETY


def ascent(size):
    return size * 0.80


def descent(size):
    return size * 0.22


def line_height(size):
    return size * 1.32


def _greedy(words, size, bold, max_w):
    lines, cur = [], ""
    for word in words:
        trial = (cur + " " + word).strip()
        if cur and text_width(trial, size, bold) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines or [""]


def wrap(text, size, bold, max_w):
    """Greedy wrap at max_w, then the narrowest width that keeps the same line count, so a paragraph
    breaks into even lines instead of leaving one orphaned word on the last line."""
    words = text.split()
    lines = _greedy(words, size, bold, max_w)
    n = len(lines)
    if n > 1:
        lo, hi = max_w * 0.5, max_w
        for _ in range(14):
            mid = (lo + hi) / 2
            if len(_greedy(words, size, bold, mid)) == n and all(text_width(l, size, bold) <= mid + 0.01 or " " not in l for l in _greedy(words, size, bold, mid)):
                hi = mid
            else:
                lo = mid
        lines = _greedy(words, size, bold, hi)
    return lines


class Rect:
    def __init__(self, x, y, w, h, kind="box", name=""):
        self.x, self.y, self.w, self.h, self.kind, self.name = x, y, w, h, kind, name

    @property
    def cx(self):
        return self.x + self.w / 2

    @property
    def cy(self):
        return self.y + self.h / 2

    @property
    def r(self):
        return self.x + self.w

    @property
    def b(self):
        return self.y + self.h

    def inside(self, other, pad=0.0):
        return (self.x >= other.x + pad - 0.01 and self.y >= other.y + pad - 0.01
                and self.r <= other.r - pad + 0.01 and self.b <= other.b - pad + 0.01)

    def hits(self, other, margin=0.0):
        return not (self.r <= other.x + margin or other.r <= self.x + margin
                    or self.b <= other.y + margin or other.b <= self.y + margin)


class Scene:
    """Collects shapes, texts and lines, emits the SVG and verifies the geometry."""

    def __init__(self, name, title=None):
        self.name = name
        self.shapes = []     # (Rect, svg, role)   role: box | backdrop | diamond
        self.texts = []      # (Rect bbox, svg, container Rect|None, label)
        self.lines = []      # (points, svg, ends(set of Rect), decor)
        self.height = 0

    # ---- emitters -------------------------------------------------------------------
    def rect(self, rect, fill, stroke, sw=1.2, rx=5, dash=None, role="box"):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        svg = (f'<rect x="{rect.x:.1f}" y="{rect.y:.1f}" width="{rect.w:.1f}" height="{rect.h:.1f}" rx="{rx}" '
               f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')
        rect.kind = role
        self.shapes.append((rect, svg, role))
        return rect

    def diamond(self, rect, fill, stroke, sw=1.4):
        pts = f"{rect.cx:.1f},{rect.y:.1f} {rect.r:.1f},{rect.cy:.1f} {rect.cx:.1f},{rect.b:.1f} {rect.x:.1f},{rect.cy:.1f}"
        svg = f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="round"/>'
        rect.kind = "diamond"
        self.shapes.append((rect, svg, "diamond"))
        return rect

    def text(self, x, baseline, s, size=12, color=INK, bold=False, anchor="start", container=None, label=""):
        w = text_width(s, size, bold)
        left = x if anchor == "start" else (x - w / 2 if anchor == "middle" else x - w)
        bbox = Rect(left, baseline - ascent(size), w, ascent(size) + descent(size), "text")
        weight = ' font-weight="bold"' if bold else ""
        svg = (f'<text x="{x:.1f}" y="{baseline:.1f}" font-size="{size}" fill="{color}" text-anchor="{anchor}"{weight}>'
               f'{escape(s)}</text>')
        self.texts.append((bbox, svg, container, label or s))
        return bbox

    def lines_in(self, rect, lines, color=None, tone="white", valign="middle", pad=8, anchor="middle", x=None):
        """Write `lines` [(text, size, bold, color)] stacked inside `rect`, vertically centered."""
        heights = [line_height(s) for _, s, _, _ in lines]
        total = sum(heights)
        y = rect.cy - total / 2 if valign == "middle" else rect.y + pad
        for (s, size, bold, col), h in zip(lines, heights):
            base = y + h / 2 + (ascent(size) - descent(size)) / 2
            tx = (rect.cx if anchor == "middle" else (x if x is not None else rect.x + pad))
            self.text(tx, base, s, size, col or color or TEXT_ON.get(tone, INK), bold, anchor, container=rect)
            y += h

    def line(self, points, color, sw=1.6, dash=None, arrow=None, ends=(), decor=False, arrow_start=False):
        """Polyline with optional arrowheads (drawn as polygons: no <marker>, so every renderer agrees)."""
        pts = list(points)
        d = f' stroke-dasharray="{dash}"' if dash else ""
        body = list(pts)
        heads = []
        if arrow:
            heads.append(self._head(pts[-2], pts[-1], color))
            body[-1] = self._pull_back(pts[-2], pts[-1], 7)
        if arrow_start:
            heads.append(self._head(pts[1], pts[0], color))
            body[0] = self._pull_back(pts[1], pts[0], 7)
        poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in body)
        svg = (f'<polyline points="{poly}" fill="none" stroke="{color}" stroke-width="{sw}"{d} '
               f'stroke-linejoin="round" stroke-linecap="round"/>' + "".join(heads))
        self.lines.append((pts, svg, set(map(id, ends)), decor, ends))

    @staticmethod
    def _pull_back(a, b, d):
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = math.hypot(dx, dy) or 1
        return (b[0] - dx / n * d, b[1] - dy / n * d)

    @staticmethod
    def _head(a, b, color, size=8):
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = math.hypot(dx, dy) or 1
        ux, uy = dx / n, dy / n
        bx, by = b[0] - ux * size, b[1] - uy * size
        px, py = -uy * size * 0.45, ux * size * 0.45
        return (f'<polygon points="{b[0]:.1f},{b[1]:.1f} {bx + px:.1f},{by + py:.1f} {bx - px:.1f},{by - py:.1f}" '
                f'fill="{color}"/>')

    # ---- verification ---------------------------------------------------------------
    def verify(self, height):
        canvas = Rect(0, 0, W, height)
        problems = []
        texts = self.texts
        for bbox, _, container, label in texts:
            if not bbox.inside(canvas, 4):
                problems.append(f"text {label!r} leaves the canvas")
            if container is not None:
                if container.kind == "diamond":
                    for px in (bbox.x, bbox.r):
                        for py in (bbox.y, bbox.b):
                            if abs(px - container.cx) / (container.w / 2) + abs(py - container.cy) / (container.h / 2) > 0.98:
                                problems.append(f"text {label!r} pokes out of its diamond")
                                break
                elif not bbox.inside(container, 3):
                    problems.append(f"text {label!r} does not fit its box ({bbox.w:.0f} wide in {container.w:.0f})")
        for i in range(len(texts)):
            for j in range(i + 1, len(texts)):
                if texts[i][0].hits(texts[j][0], 0.5):
                    problems.append(f"texts overlap: {texts[i][3]!r} / {texts[j][3]!r}")
        for bbox, _, container, label in texts:
            for rect, _, role in self.shapes:
                if rect is container or not bbox.hits(rect):
                    continue
                if container is not None and container.inside(rect):
                    continue
                if role == "backdrop" and bbox.inside(rect):
                    continue
                if role == "diamond":
                    problems.append(f"text {label!r} touches a diamond it does not belong to")
                    continue
                if bbox.inside(rect) and container is None and role != "box":
                    continue
                problems.append(f"text {label!r} overlaps a shape")
        shapes = self.shapes
        for i in range(len(shapes)):
            for j in range(i + 1, len(shapes)):
                a, b = shapes[i][0], shapes[j][0]
                if a.hits(b) and not (a.inside(b) or b.inside(a)):
                    problems.append(f"shapes overlap at ({a.x:.0f},{a.y:.0f}) and ({b.x:.0f},{b.y:.0f})")
        for pts, _, end_ids, decor, ends in self.lines:
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                seg = Rect(min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1))
                for bbox, _, _, label in texts:
                    if _seg_hits(seg, bbox, 1.0):
                        problems.append(f"a line crosses the text {label!r}")
                if decor:
                    continue
                for rect, _, role in self.shapes:
                    if role == "backdrop" or id(rect) in end_ids:
                        continue
                    if _seg_hits(seg, rect, -1.0):
                        problems.append(f"a line crosses a box at ({rect.x:.0f},{rect.y:.0f})")
        return problems

    # ---- output ---------------------------------------------------------------------
    def drawio(self, height):
        """The same figure as a draw.io (mxGraph) file, so it can be opened and edited in draw.io.
        The shipped SVGs are generated by tools/build_diagrams.py; this file is a convenience copy."""
        cells, n = [], 1

        def cid():
            nonlocal n
            n += 1
            return f"c{n}"

        def style(**kw):
            return ";".join(f"{k}={v}" for k, v in kw.items()) + ";"

        cells.append(f'<mxCell id="{cid()}" value="" style="rounded=1;arcSize=2;html=0;fillColor={CARD};strokeColor={CARD_LINE};" '
                     f'vertex="1" parent="1"><mxGeometry x="1" y="1" width="{W - 2}" height="{height - 2}" as="geometry"/></mxCell>')
        for rect, svg, role in self.shapes:
            import re
            fill = re.search(r'fill="([^"]+)"', svg).group(1)
            stroke = re.search(r'stroke="([^"]+)"', svg).group(1)
            sw = re.search(r'stroke-width="([^"]+)"', svg).group(1)
            dashed = 'stroke-dasharray' in svg
            st = style(shape="rhombus" if role == "diamond" else "mxgraph.basic.rect", rounded="1" if role != "diamond" else "0",
                       whiteSpace="wrap", html="0", fillColor=("none" if fill == "none" else fill), strokeColor=stroke,
                       strokeWidth=sw, dashed="1" if dashed else "0")
            if role != "diamond":
                st = style(rounded="1", arcSize="12", html="0", fillColor=("none" if fill == "none" else fill), strokeColor=stroke,
                           strokeWidth=sw, dashed="1" if dashed else "0")
            cells.append(f'<mxCell id="{cid()}" value="" style="{st}" vertex="1" parent="1"><mxGeometry x="{rect.x:.1f}" y="{rect.y:.1f}" '
                         f'width="{rect.w:.1f}" height="{rect.h:.1f}" as="geometry"/></mxCell>')
        import re
        for bbox, svg, container, label in self.texts:
            color = re.search(r'fill="([^"]+)"', svg).group(1)
            size = re.search(r'font-size="([^"]+)"', svg).group(1)
            anchor = re.search(r'text-anchor="([^"]+)"', svg).group(1)
            bold = 'font-weight="bold"' in svg
            align = {"start": "left", "middle": "center", "end": "right"}[anchor]
            st = style(text="", html="0", strokeColor="none", fillColor="none", align=align, verticalAlign="middle", fontSize=size, fontColor=color,
                       fontStyle="1" if bold else "0", spacing="0", whiteSpace="nowrap")
            cells.append(f'<mxCell id="{cid()}" value="{escape(label, quote=True)}" style="{st}" vertex="1" parent="1">'
                         f'<mxGeometry x="{bbox.x:.1f}" y="{bbox.y:.1f}" width="{bbox.w:.1f}" height="{bbox.h:.1f}" as="geometry"/></mxCell>')
        for pts, svg, _, decor, _ in self.lines:
            color = re.search(r'stroke="([^"]+)"', svg).group(1)
            sw = re.search(r'stroke-width="([^"]+)"', svg).group(1)
            dashed = 'stroke-dasharray' in svg
            heads = svg.count("<polygon")
            st = style(endArrow="classic" if heads >= 1 else "none", startArrow="classic" if heads >= 2 else "none",
                       strokeColor=color, strokeWidth=sw, dashed="1" if dashed else "0", html="0", edgeStyle="none")
            mids = "".join(f'<mxPoint x="{x:.1f}" y="{y:.1f}"/>' for x, y in pts[1:-1])
            arr = f'<Array as="points">{mids}</Array>' if mids else ""
            cells.append(f'<mxCell id="{cid()}" style="{st}" edge="1" parent="1"><mxGeometry relative="1" as="geometry">'
                         f'<mxPoint x="{pts[0][0]:.1f}" y="{pts[0][1]:.1f}" as="sourcePoint"/>'
                         f'<mxPoint x="{pts[-1][0]:.1f}" y="{pts[-1][1]:.1f}" as="targetPoint"/>{arr}</mxGeometry></mxCell>')
        return ('<mxfile host="app.diagrams.net"><diagram name="%s"><mxGraphModel dx="%d" dy="%d" grid="1" gridSize="10" page="1" '
                'pageWidth="%d" pageHeight="%d"><root><mxCell id="0"/><mxCell id="1" parent="0"/>%s</root></mxGraphModel></diagram></mxfile>\n'
                % (escape(self.name), W, height, W, height, "".join(cells)))

    def svg(self, height):
        out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{height:.0f}" viewBox="0 0 {W} {height:.0f}" '
               f'font-family="{FONT}">',
               f'<rect x="1" y="1" width="{W - 2}" height="{height - 2:.0f}" rx="8" fill="{CARD}" stroke="{CARD_LINE}"/>']
        out += [s for _, s, role in self.shapes if role == "backdrop"]
        out += [s for _, s, role in self.shapes if role != "backdrop"]
        out += [l[1] for l in self.lines]
        out += [t[1] for t in self.texts]
        out.append("</svg>")
        return "\n".join(out) + "\n"


def _seg_hits(seg, rect, margin):
    """Axis-aligned segment (as a degenerate rect) against a rect; margin<0 shrinks the rect."""
    m = -margin
    r = Rect(rect.x + m, rect.y + m, max(rect.w - 2 * m, 0), max(rect.h - 2 * m, 0))
    return not (seg.r < r.x or r.r < seg.x or seg.b < r.y or r.b < seg.y)


class Cell:
    """One box of a row: text lines (text, size, bold, color), a tone and optional dash."""

    def __init__(self, *lines, tone="white", dash=None, minw=0, sw=1.2, padx=10, pady=8, size=12, bold=False, color=None):
        self.lines = []
        for ln in lines:
            if isinstance(ln, str):
                ln = (ln, size, bold, color)
            self.lines.append(ln + (None,) * (4 - len(ln)))
        self.tone, self.dash, self.minw, self.sw, self.padx, self.pady = tone, dash, minw, sw, padx, pady

    def width(self, scale=1.0):
        return max(self.minw, max(text_width(s, sz * scale, b) for s, sz, b, _ in self.lines) + 2 * self.padx)

    def height(self, scale=1.0):
        return sum(line_height(sz * scale) for _, sz, _, _ in self.lines) + 2 * self.pady


class Fig:
    """Vertical flow layout: title, paragraphs, rows of boxes, graphs; the height follows the content."""

    def __init__(self, name, title, margin=22):
        self.scene = Scene(name)
        self.name = name
        self.m = margin
        self.y = 16
        self.avail = W - 2 * margin
        if title:
            self.scene.text(W / 2, self.y + 15, title, 15, INK, True, "middle")
            self.y += 38

    def gap(self, h):
        self.y += h

    def para(self, s, size=12, color=MUTED, bold=False, align="left", width=None, gap=6, x=None):
        width = width or self.avail
        x0 = self.m if x is None else x
        for ln in wrap(s, size, bold, width):
            h = line_height(size)
            base = self.y + h / 2 + (ascent(size) - descent(size)) / 2
            if align == "center":
                self.scene.text(x0 + width / 2, base, ln, size, color, bold, "middle")
            else:
                self.scene.text(x0, base, ln, size, color, bold, "start")
            self.y += h
        self.y += gap

    def row(self, cells, gap=4, align="center", x0=None, avail=None, uniform=False):
        """Place cells side by side. Shrinks the text a little (down to 80 %) when the row is too wide;
        raises when even that is not enough, so a figure can never silently overflow."""
        avail = avail or self.avail
        scale = 1.0
        while True:
            widths = [c.width(scale) for c in cells]
            if uniform:
                widths = [max(widths)] * len(cells)
            total = sum(widths) + gap * (len(cells) - 1)
            if total <= avail + 0.01:
                break
            scale -= 0.02
            if scale < 0.8:
                raise ValueError(f"{self.name}: row of {len(cells)} cells is {total:.0f}px, only {avail:.0f} available")
        height = max(c.height(scale) for c in cells)
        if align == "stretch" and total < avail:
            extra = (avail - total) / len(cells)
            widths = [w + extra for w in widths]
            total = avail
        start = (self.m + (self.avail - total) / 2) if x0 is None and align != "left" else (x0 if x0 is not None else self.m)
        if align == "stretch":
            start = x0 if x0 is not None else self.m
        rects, x = [], start
        for c, w in zip(cells, widths):
            r = Rect(x, self.y, w, height, "box")
            self.scene.rect(r, FILL[c.tone], STROKE[c.tone], c.sw, 5, c.dash)
            self.scene.lines_in(r, [(s, sz * scale, b, col) for s, sz, b, col in c.lines], tone=c.tone)
            rects.append(r)
            x += w + gap
        self.y += height
        return rects

    def group(self, rects, color, label=None, dash="5 3", pad=5, label_color=None, label_size=11):
        """Dashed outline around a run of cells (cells stay inside it, so this is legal nesting)."""
        x0, x1 = min(r.x for r in rects) - pad, max(r.r for r in rects) + pad
        y0, y1 = min(r.y for r in rects) - pad, max(r.b for r in rects) + pad
        g = Rect(x0, y0, x1 - x0, y1 - y0, "backdrop")
        self.scene.rect(g, "none", color, 1.8, 7, dash, role="backdrop")
        return g

    def under(self, rects, labels, size=11, colors=None, gap=8, span=None):
        """Caption under cells; `labels` is a list of (text, first_cell, last_cell)."""
        y = max(r.b for r in rects) + gap
        top = y
        for text, a, b in labels:
            xa, xb = rects[a].x, rects[b].r
            col = colors.get(text) if colors else None
            self.scene.line([(xa + 1, y), (xb - 1, y)], col or MUTED, 1.6, decor=True)
            base = y + 6 + line_height(size) / 2 + (ascent(size) - descent(size)) / 2
            self.scene.text((xa + xb) / 2, base, text, size, col or MUTED, False, "middle")
        self.y = top + 6 + line_height(size) + 4

    def textbox(self, s, tone="white", size=12, number=None, pad=10, bold=False, color=None):
        """Full-width box with wrapped, left-aligned text (checklists). Returns its Rect."""
        inner = self.avail - 2 * pad - (24 if number is not None else 0)
        lines = wrap(s, size, bold, inner)
        h = len(lines) * line_height(size) + 2 * pad - 2
        r = Rect(self.m, self.y, self.avail, h, "box")
        self.scene.rect(r, FILL[tone], STROKE[tone], 1.2, 6)
        x = r.x + pad + (24 if number is not None else 0)
        if number is not None:
            badge = Rect(r.x + pad, r.cy - 9, 18, 18, "box")
            self.scene.rect(badge, STROKE[tone], STROKE[tone], 1, 9)
            self.scene.text(badge.cx, badge.cy + 3.3, str(number), 11, "#ffffff", True, "middle", container=badge)
        y = r.cy - len(lines) * line_height(size) / 2
        for ln in lines:
            hh = line_height(size)
            self.scene.text(x, y + hh / 2 + (ascent(size) - descent(size)) / 2, ln, size,
                            color or TEXT_ON.get(tone, INK), bold, "start", container=r)
            y += hh
        self.y += h
        return r

    def arrow_down(self, length=14, color=MUTED, x=None):
        x = W / 2 if x is None else x
        self.scene.line([(x, self.y), (x, self.y + length)], color, 1.5, arrow=True, decor=True)
        self.y += length

    def table_card(self, tone, title, sub, access, codes, col2=210, size=12):
        """Wide card with a title/sub-title on the left and an access/detail pair on the right."""
        pad = 12
        l = [(title, 14, True, TEXT_ON[tone]), (sub, size, False, INK)]
        rt = [(access, size + 1, True, TEXT_ON[tone])] + [(t, size, False, INK) for t in wrap(codes, size, False, self.avail - col2 - 2 * pad)]
        hl = sum(line_height(sz) for _, sz, _, _ in l)
        hr = sum(line_height(sz) for _, sz, _, _ in rt)
        h = max(hl, hr) + 2 * pad - 2
        r = Rect(self.m, self.y, self.avail, h, "box")
        self.scene.rect(r, FILL[tone], STROKE[tone], 1.4, 7)
        for lines, x in ((l, r.x + pad), (rt, r.x + col2)):
            y = r.cy - sum(line_height(sz) for _, sz, _, _ in lines) / 2
            for s_, sz, b, c in lines:
                hh = line_height(sz)
                self.scene.text(x, y + hh / 2 + (ascent(sz) - descent(sz)) / 2, s_, sz, c, b, "start", container=r)
                y += hh
        self.y += h
        return r

    def finish(self, pad=16):
        height = math.ceil(self.y + pad)
        problems = self.scene.verify(height)
        if problems:
            raise AssertionError(f"{self.name}: " + "; ".join(sorted(set(problems))))
        self.last_drawio = self.scene.drawio(height)
        return self.scene.svg(height), height


# ---------------------------------------------------------------------------------------
# Graphs: nodes on a grid, orthogonal connectors, labels
# ---------------------------------------------------------------------------------------
class Node:
    def __init__(self, id, *lines, col=0, row=0, kind="box", tone="white", colspan=1, size=12, bold=False, dash=None, minw=0):
        self.id, self.col, self.row, self.kind, self.tone, self.colspan, self.dash, self.minw = id, col, row, kind, tone, colspan, dash, minw
        self.raw = [(l, size, bold, None) if isinstance(l, str) else l + (None,) * (4 - len(l)) for l in lines]
        self.rect = None
        self.lines = None


class Graph:
    def __init__(self, fig, nodes, cols, hgap=18, vgap=44, row_gaps=None, left=None, width=None):
        self.fig, self.nodes = fig, {n.id: n for n in nodes}
        self.cols = cols
        self.hgap, self.vgap, self.row_gaps = hgap, vgap, row_gaps or {}
        self.left = fig.m if left is None else left
        self.width = fig.avail if width is None else width
        self._layout()

    def _layout(self):
        colw = (self.width - self.hgap * (self.cols - 1)) / self.cols
        self.colw = colw
        for n in self.nodes.values():
            span_w = colw * n.colspan + self.hgap * (n.colspan - 1)
            inner = span_w - (46 if n.kind == "diamond" else 20)
            if n.kind == "diamond":
                inner = (span_w - 24) / 1.65
            lines = []
            for s, sz, b, c in n.raw:
                for part in wrap(s, sz, b, inner):
                    lines.append((part, sz, b, c))
            n.lines = lines
            tw = max(text_width(s, sz, b) for s, sz, b, _ in lines)
            th = sum(line_height(sz) for _, sz, _, _ in lines)
            if n.kind == "diamond":
                n.w, n.h = max(n.minw, tw * 1.65 + 24), th * 2.0 + 18
            else:
                n.w, n.h = max(n.minw, tw + 22), th + 16
            n.w = min(n.w, span_w) if n.kind != "diamond" else n.w
        rows = sorted({n.row for n in self.nodes.values()})
        y = self.fig.y
        self.row_y, self.row_h = {}, {}
        for r in rows:
            h = max(n.h for n in self.nodes.values() if n.row == r)
            self.row_y[r], self.row_h[r] = y, h
            y += h + self.row_gaps.get(r, self.vgap)
        self.bottom = y - self.row_gaps.get(rows[-1], self.vgap)
        for n in self.nodes.values():
            cx = self.left + n.col * (colw + self.hgap) + (colw * n.colspan + self.hgap * (n.colspan - 1)) / 2
            cy = self.row_y[n.row] + self.row_h[n.row] / 2
            n.rect = Rect(cx - n.w / 2, cy - n.h / 2, n.w, n.h, n.kind)
            if n.kind == "diamond":
                self.fig.scene.diamond(n.rect, FILL[n.tone], STROKE[n.tone])
            else:
                self.fig.scene.rect(n.rect, FILL[n.tone], STROKE[n.tone], 1.4, 18 if n.kind == "pill" else 6, n.dash)
            self.fig.scene.lines_in(n.rect, n.lines, tone=n.tone)
        self.fig.y = self.bottom

    def anchor(self, node, side):
        r = self.nodes[node].rect
        return {"t": (r.cx, r.y), "b": (r.cx, r.b), "l": (r.x, r.cy), "r": (r.r, r.cy)}[side]

    def edge(self, a, b, exit="b", enter="t", label=None, color=MUTED, dash=None, label_side=None, both=False, sw=1.6, via=None, label_at=0.5):
        p, q = self.anchor(a, exit), self.anchor(b, enter)
        pts = [p]
        if via is not None:
            pts += via
        elif exit in "lr" and enter in "tb":
            pts.append((q[0], p[1]))
        elif exit in "tb" and enter in "lr":
            pts.append((p[0], q[1]))
        elif exit in "tb" and enter in "tb" and abs(p[0] - q[0]) > 0.5:
            ym = (p[1] + q[1]) / 2
            pts += [(p[0], ym), (q[0], ym)]
        elif exit in "lr" and enter in "lr" and abs(p[1] - q[1]) > 0.5:
            xm = (p[0] + q[0]) / 2
            pts += [(xm, p[1]), (xm, q[1])]
        pts.append(q)
        ends = (self.nodes[a].rect, self.nodes[b].rect)
        self.fig.scene.line(pts, color, sw, dash, arrow=True, arrow_start=both, ends=ends)
        if label:
            (x1, y1), (x2, y2) = pts[0], pts[1]
            mx, my = x1 + (x2 - x1) * label_at, y1 + (y2 - y1) * label_at
            size = 11
            if abs(y2 - y1) < 0.5:                                    # horizontal first segment
                side = label_side or "above"
                base = my - 5 if side == "above" else my + 5 + ascent(size)
                self.fig.scene.text(mx, base, label, size, color if color != MUTED else MUTED, True, "middle")
            else:                                                     # vertical first segment
                side = label_side or "right"
                ax = mx + 7 if side == "right" else mx - 7
                self.fig.scene.text(ax, my + ascent(size) / 2 - 1, label, size, color if color != MUTED else MUTED, True,
                                    "start" if side == "right" else "end")
        return pts
