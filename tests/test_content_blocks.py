import unittest

from pydantic import ValidationError
from streamlit.testing.v1 import AppTest

from app.schemas.dashboard import CalloutView, DividerView


class ContentBlockTests(unittest.TestCase):
    def test_schema_keeps_divider_compact_and_validates_message(self):
        divider = DividerView(id="divider", type="divider", order=1, layout={"width": 6, "height": 40})
        self.assertEqual(divider.layout.height, 40)
        self.assertIsNone(divider.dataset_id)
        config = {"id": "message", "type": "callout", "order": 2, "layout": {"width": 6, "height": 76}}
        message = CalloutView(**config, content=" Details ", tone="warning")
        self.assertEqual(message.content, "Details")
        with self.assertRaises(ValidationError):
            CalloutView(**config, content="  ")
        with self.assertRaises(ValidationError):
            CalloutView(**config, content="Details", tone="unknown")

    def test_renders_native_streamlit_elements(self):
        app = AppTest.from_string("""
from app.services.renderers.render_core import render_component
render_component({"id": "line", "type": "divider", "layout": {"height": 40}}, None, None)
for tone in ("info", "success", "warning", "error"):
    render_component({"id": tone, "type": "callout", "tone": tone, "content": tone}, None, None)
""", default_timeout=20).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.get("divider")), 1)
        for tone in ("info", "success", "warning", "error"):
            self.assertEqual(app.get(tone)[0].value, tone)
