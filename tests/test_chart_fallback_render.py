"""Tests for OOXML chart → PNG fallback rendering."""

from __future__ import annotations

import io
import unittest
from pathlib import Path

from PIL import Image

from algae_extractor.reader import (
    _excel_serial_to_year,
    _looks_like_excel_serial_dates,
    _render_chart_to_png,
)

ROOT = Path(__file__).resolve().parents[1]


# word/charts/chart1.xml of "Peridinium gatunense 2026-11-19.docx", the last source document
# that embedded a chart; no file under data/raw/ does since its Fig. 1 became a picture.
CHART_FIXTURE = ROOT / "tests/fixtures/chart1.xml"


class TestChartFallbackRender(unittest.TestCase):
    def test_excel_serial_years(self) -> None:
        self.assertTrue(_looks_like_excel_serial_dates([25572.0, 30000.0, 44196.0]))
        self.assertFalse(_looks_like_excel_serial_dates([1990.0, 2000.0, 2010.0]))
        self.assertEqual(_excel_serial_to_year(25572), 1970)

    def test_renders_source_chart_with_axis_ink(self) -> None:
        png = _render_chart_to_png(CHART_FIXTURE.read_bytes())
        self.assertIsNotNone(png)
        assert png is not None
        image = Image.open(io.BytesIO(png)).convert("L")
        width, height = image.size
        # Tick labels sit outside the plot area: left of the y axis and below the x axis.
        for name, box in {
            "y-axis labels": (0, 0, int(width * 0.08), height),
            "x-axis labels": (0, int(height * 0.9), width, height),
        }.items():
            dark_pixels = sum(image.crop(box).histogram()[:128])
            self.assertGreater(dark_pixels, 100, f"no {name} drawn")


if __name__ == "__main__":
    unittest.main()
