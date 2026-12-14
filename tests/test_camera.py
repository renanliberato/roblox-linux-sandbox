"""Camera script generation stays inside the numbers the caller passed."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from lib.camera_script import hold_seconds, render  # noqa: E402


class CameraTests(unittest.TestCase):
    def test_render_contains_vectors(self) -> None:
        text = render((22, 14, 22), (0, 4, 0), 55, 8)
        self.assertIn("Vector3.new(22, 14, 22)", text)
        self.assertIn("Vector3.new(0, 4, 0)", text)
        self.assertIn("Enum.CameraType.Scriptable", text)
        self.assertIn("FieldOfView", text)

    def test_hold_covers_last_shot(self) -> None:
        self.assertEqual(hold_seconds(2, [4, 8]), 8)
        with self.assertRaises(SystemExit):
            hold_seconds(10, [4])


if __name__ == "__main__":
    unittest.main()
