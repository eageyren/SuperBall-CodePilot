from __future__ import annotations

import unittest

from core.page_inspector import PageInspector


class PageInspectorTests(unittest.TestCase):
    def test_parse_controls_extracts_required_display_fields(self) -> None:
        xml = (
            '<hierarchy><node text="兑换" resource-id="demo:id/action" '
            'class="android.widget.Button" bounds="[1,2][3,4]" clickable="true" />'
            '<node content-desc="返回" class="android.widget.ImageButton" bounds="[0,0][1,1]" />'
            '<node class="android.view.View" /></hierarchy>'
        )

        controls = PageInspector.parse_controls(xml)

        self.assertEqual(len(controls), 2)
        self.assertEqual(controls[0].text, "兑换")
        self.assertEqual(controls[0].resource_id, "demo:id/action")
        self.assertTrue(controls[0].clickable)
        self.assertEqual(controls[1].text, "返回")


if __name__ == "__main__":
    unittest.main()
