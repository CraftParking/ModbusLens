"""The concept diagrams are built from models by tools/build_diagrams.py, never hand-placed.

Building a figure runs the layout kit's geometry checks (no overlapping or overflowing text,
boxes or connectors, nothing outside the canvas), so this test fails on any layout problem. It
also checks that the SVGs and draw.io copies in the repository are exactly what the models
produce, so a figure cannot be edited by hand without the model noticing.

Run:  python -m unittest tests.test_diagram_geometry      (no GUI and no fonts needed)
"""
import os
import re
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "tools"))

import build_diagrams  # noqa: E402
import diagram_kit  # noqa: E402

DIAGRAMS = os.path.join(_ROOT, "docs", "assets", "diagrams")
SOURCES = os.path.join(_ROOT, "tools", "diagram_src")


def _read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read().replace("\r\n", "\n")


class TestDiagramGeometry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.built = build_diagrams.build_all()          # raises on any geometry problem

    def test_every_figure_builds_without_layout_problems(self):
        self.assertGreaterEqual(len(self.built), 30)

    def test_svgs_on_disk_are_what_the_models_produce(self):
        on_disk = {f[:-4] for f in os.listdir(DIAGRAMS) if f.endswith(".svg")}
        self.assertEqual(on_disk, set(self.built), "run python tools/build_diagrams.py")
        for name, (svg, _) in self.built.items():
            with self.subTest(figure=name):
                self.assertEqual(_read(os.path.join(DIAGRAMS, name + ".svg")), svg,
                                 "%s.svg is out of date: run python tools/build_diagrams.py" % name)

    def test_drawio_copies_are_current(self):
        for name, (_, drawio) in self.built.items():
            with self.subTest(figure=name):
                self.assertEqual(_read(os.path.join(SOURCES, name + ".drawio")), drawio)

    def test_figures_are_one_width_and_inside_their_canvas(self):
        for name, (svg, _) in self.built.items():
            with self.subTest(figure=name):
                self.assertIn('width="%d"' % diagram_kit.W, svg)
                self.assertIsNone(re.search(r"<text[^>]*>\s*</text>", svg), "empty label")

    def test_the_checker_catches_overlaps(self):
        fig = diagram_kit.Fig("bad", "t")
        fig.scene.rect(diagram_kit.Rect(50, 60, 100, 40), "#fff", "#000")
        fig.scene.rect(diagram_kit.Rect(120, 80, 100, 40), "#fff", "#000")      # crosses the first box
        fig.scene.text(60, 70, "this text runs over the edge of the box and beyond", 12)
        fig.y = 150
        with self.assertRaises(AssertionError):
            fig.finish()

    def test_protocol_values_are_computed(self):
        self.assertEqual(build_diagrams.crc16(build_diagrams.REQ), 0x5084)
        self.assertEqual(build_diagrams.lrc(build_diagrams.REQ), 0x92)


if __name__ == "__main__":
    unittest.main()
