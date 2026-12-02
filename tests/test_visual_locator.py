from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from core.visual_locator import ScreenRegion, VisualLocator, VisualLocatorError


class VisualLocatorTests(unittest.TestCase):
    def _write_scene(self, path: Path) -> tuple[np.ndarray, np.ndarray]:
        rng = np.random.default_rng(20261202)
        scene = rng.integers(0, 256, size=(100, 140, 3), dtype=np.uint8)
        template = scene[30:50, 40:70].copy()
        self.assertTrue(cv2.imwrite(str(path), scene))
        return scene, template

    def test_match_template_and_resolve_relative_region(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            screenshot = root / "screen.png"
            _, template = self._write_scene(screenshot)
            templates_dir = root / "templates"
            templates_dir.mkdir()
            self.assertTrue(cv2.imwrite(str(templates_dir / "dialog.png"), template))
            locator = VisualLocator(templates_dir, default_threshold=0.99)

            report = locator.inspect(
                screenshot,
                templates={"dialog": {"file": "dialog.png"}},
                regions={"input": {"anchor": "dialog", "relative": [0.2, 0.5, 0.4, 0.25]}},
            )

        self.assertTrue(report.matches[0].matched)
        self.assertEqual(report.matches[0].region, ScreenRegion(40, 30, 30, 20))
        self.assertEqual(report.resolved_regions["input"], ScreenRegion(46, 40, 12, 5))

    def test_create_template_rejects_out_of_bounds_crop(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            screenshot = root / "screen.png"
            self._write_scene(screenshot)
            locator = VisualLocator(root / "templates")

            with self.assertRaisesRegex(VisualLocatorError, "超出源截图尺寸"):
                locator.create_template(screenshot, "dialog", (120, 90, 30, 20))

    def test_unmatched_anchor_does_not_resolve_region(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            screenshot = root / "screen.png"
            self._write_scene(screenshot)
            templates_dir = root / "templates"
            templates_dir.mkdir()
            different = np.random.default_rng(99).integers(0, 256, size=(20, 30, 3), dtype=np.uint8)
            self.assertTrue(cv2.imwrite(str(templates_dir / "missing.png"), different))
            locator = VisualLocator(templates_dir, default_threshold=0.9999)

            report = locator.inspect(
                screenshot,
                templates={"dialog": {"file": "missing.png"}},
                regions={"input": {"anchor": "dialog", "relative": [0.1, 0.1, 0.2, 0.2]}},
            )

        self.assertFalse(report.matches[0].matched)
        self.assertNotIn("input", report.resolved_regions)
        self.assertIn("input", report.unresolved_regions)

    def test_uniform_template_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            screenshot = root / "screen.png"
            self._write_scene(screenshot)
            templates_dir = root / "templates"
            templates_dir.mkdir()
            self.assertTrue(cv2.imwrite(str(templates_dir / "flat.png"), np.full((20, 30, 3), 255, dtype=np.uint8)))
            locator = VisualLocator(templates_dir)

            with self.assertRaisesRegex(VisualLocatorError, "纯色"):
                locator.match_template(screenshot, "flat", "flat.png")


if __name__ == "__main__":
    unittest.main()
