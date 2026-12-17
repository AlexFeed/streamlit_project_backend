import unittest
from typing import ClassVar, Literal

from pydantic import Field, ValidationError

from app.domain.streamlit_components import (
    BaseCompactComponent,
    BaseComponentDTO,
    ComponentRegistry,
    ExportContext,
    PreviewContext,
    component_registry,
)
from app.schemas.dashboard import validate_dashboard_schema
from app.services.generator_service import (
    generate_export_bundle,
    generate_streamlit_code,
)


def _base_schema(views: list[dict], filters: list[dict] | None = None) -> dict:
    return {
        "version": 2,
        "dashboard": {"title": "Modular Test", "grid": {"columns": 12}},
        "dataSources": [
            {
                "type": "backend_dataset",
                "datasetId": "ds-1",
                "name": "sales.csv",
                "fields": ["region", "sales"],
            }
        ],
        "filters": filters or [],
        "views": views,
    }


class ComponentRegistryTests(unittest.TestCase):
    def test_builtin_registry_contains_all_13_component_types(self):
        expected = {
            "selectbox",
            "data_control",
            "line_chart",
            "bar_chart",
            "area_chart",
            "scatter_plot",
            "metric",
            "progress",
            "table",
            "text",
            "page_link",
            "layout_group",
            "tab_group",
        }
        self.assertEqual(set(component_registry.list_types()), expected)

    def test_registry_rejects_unknown_type_and_empty_type(self):
        registry = ComponentRegistry()
        with self.assertRaises(ValueError):
            registry.resolve("does_not_exist")
        with self.assertRaises(ValueError):
            registry.resolve("")

    def test_zero_touch_custom_component_validates_exports_and_collects_requirements(
        self,
    ):
        class CustomBadgeDTO(BaseComponentDTO):
            """Synthetic badge DTO used to prove zero-touch extensibility."""

            type: Literal["custom_badge"]
            badge_text: str = Field(min_length=1, alias="badgeText")

        class CustomBadgeComponent(BaseCompactComponent[CustomBadgeDTO]):
            """Synthetic badge component requiring zero changes to core schemas/renderers."""

            component_type: ClassVar[str] = "custom_badge"
            dto_model: ClassVar[type[BaseComponentDTO]] = CustomBadgeDTO
            requires_dataset: ClassVar[bool] = False
            export_requirements: ClassVar[tuple[str, ...]] = ("rich>=13.0",)

            def render_preview(self, ctx: PreviewContext) -> None:
                del ctx

            def generate_code(self, ctx: ExportContext) -> list[str]:
                del ctx
                return [f"st.badge({self.dto.badge_text!r})"]

        component_registry.register(CustomBadgeComponent)
        self.addCleanup(component_registry.unregister, "custom_badge")

        schema = _base_schema(
            views=[
                {
                    "id": "badge-1",
                    "type": "custom_badge",
                    "order": 1,
                    "layout": {"width": 4, "height": 60},
                    "badgeText": "Production Ready",
                }
            ]
        )
        validated = validate_dashboard_schema(schema)
        self.assertEqual(validated["views"][0]["badgeText"], "Production Ready")
        self.assertEqual(
            component_registry.collect_export_requirements(validated),
            ["rich>=13.0"],
        )

        code = generate_streamlit_code(validated)
        compile(code, "custom_badge_app.py", "exec")
        self.assertIn("st.badge('Production Ready')", code)

        # Invalid DTO payload on the custom component is rejected by Pydantic.
        invalid_schema = _base_schema(
            views=[
                {
                    "id": "badge-2",
                    "type": "custom_badge",
                    "order": 1,
                    "layout": {"width": 4, "height": 60},
                    "badgeText": "",
                }
            ]
        )
        with self.assertRaises(ValidationError):
            validate_dashboard_schema(invalid_schema)

    def test_component_init_validates_raw_dict_and_reuses_dto_instance(self):
        raw = {
            "id": "metric-1",
            "type": "metric",
            "order": 1,
            "field": "sales",
        }
        from_dict = component_registry.create(raw)
        self.assertIsInstance(from_dict.dto, from_dict.dto_model)
        self.assertEqual(from_dict.dto.id, "metric-1")
        self.assertEqual(from_dict.dto.padding, 12)

        # Pre-validated DTO instances bypass re-validation and are kept directly.
        from_dto = component_registry.create(from_dict.dto)
        self.assertIs(from_dto.dto, from_dict.dto)

        with self.assertRaises(ValidationError):
            component_registry.create({"id": "metric-bad", "type": "metric"})


class ExportCodeQualityTests(unittest.TestCase):
    def test_text_only_dashboard_emits_no_helpers_and_no_navigation_boilerplate(self):
        schema = validate_dashboard_schema(
            _base_schema(
                views=[
                    {
                        "id": "text-1",
                        "type": "text",
                        "order": 1,
                        "layout": {"width": 6, "height": 60},
                        "content": "Hello Streamlit!",
                    }
                ]
            )
        )
        code, styles_css = generate_export_bundle(schema)
        compile(code, "text_only.py", "exec")

        self.assertNotIn("# --- Helpers ---", code)
        self.assertNotIn("def to_numeric_series", code)
        self.assertNotIn("def format_metric", code)
        self.assertNotIn("def render_vega_chart", code)
        self.assertNotIn("st.navigation", code)
        self.assertNotIn("DASHBOARD_SCHEMA", code)
        self.assertIn("st.markdown('Hello Streamlit!')", code)
        self.assertIn(".st-key-dashboard_grid", styles_css)

    def test_bar_chart_only_dashboard_tree_shakes_unused_chart_branches(self):
        schema = validate_dashboard_schema(
            _base_schema(
                views=[
                    {
                        "id": "bar-1",
                        "type": "bar_chart",
                        "datasetId": "ds-1",
                        "order": 1,
                        "layout": {"width": 6, "height": 320},
                        "title": "Sales by Region",
                        "x": "region",
                        "y": "sales",
                        "aggregation": "sum",
                    }
                ]
            )
        )
        code = generate_streamlit_code(schema)
        compile(code, "bar_only.py", "exec")

        self.assertIn("def render_vega_chart(", code)
        self.assertIn("def to_numeric_series(", code)
        self.assertNotIn("def format_metric(", code)
        self.assertIn("'type': 'bar'", code)
        self.assertNotIn("'strokeWidth': 2.5", code)
        self.assertNotIn("'size': 420", code)

    def test_multipage_export_scopes_grid_keys_per_page_in_styles_css(self):
        schema = validate_dashboard_schema(
            {
                **_base_schema(
                    views=[
                        {
                            "id": "text-1",
                            "type": "text",
                            "pageId": "page-main",
                            "order": 1,
                            "layout": {"width": 6, "height": 60},
                            "content": "Main page",
                        },
                        {
                            "id": "text-2",
                            "type": "text",
                            "pageId": "page-details",
                            "order": 2,
                            "layout": {"width": 12, "height": 60},
                            "content": "Details page",
                        },
                    ]
                ),
                "pages": [
                    {"id": "page-main", "title": "Main", "order": 1},
                    {"id": "page-details", "title": "Details", "order": 2},
                ],
            }
        )
        code, styles_css = generate_export_bundle(schema)
        compile(code, "multipage.py", "exec")

        self.assertIn("st.navigation(", code)
        self.assertIn("key='dashboard_grid_page_main'", code)
        self.assertIn("key='dashboard_grid_page_details'", code)
        self.assertIn(".st-key-dashboard_grid_page_main", styles_css)
        self.assertIn(".st-key-dashboard_grid_page_details", styles_css)

    def test_light_theme_styles_and_safe_center_alignment(self):
        schema = validate_dashboard_schema(
            {
                "version": 2,
                "dashboard": {
                    "title": "Light",
                    "theme": "light",
                    "grid": {"columns": 12},
                },
                "dataSources": [
                    {
                        "type": "backend_dataset",
                        "datasetId": "ds-1",
                        "name": "sales.csv",
                    }
                ],
                "filters": [
                    {
                        "id": "flt-1",
                        "type": "selectbox",
                        "order": 1,
                        "layout": {"width": 4, "height": 56},
                        "field": "region",
                        "widget": "pills",
                        "verticalAlignment": "center",
                    }
                ],
                "views": [],
            }
        )
        _, styles_css = generate_export_bundle(schema)
        self.assertIn("rgba(255, 255, 255, 0.96)", styles_css)
        self.assertIn("#342f2b !important;", styles_css)
        self.assertIn("justify-content: safe center !important;", styles_css)


if __name__ == "__main__":
    unittest.main()
