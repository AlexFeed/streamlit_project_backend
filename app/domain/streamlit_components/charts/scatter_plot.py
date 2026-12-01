from typing import Any, ClassVar, Literal

import pandas as pd

from app.domain.streamlit_components.base_dto import BaseComponentDTO
from app.domain.streamlit_components.charts.base_chart import (
    BaseChartComponent,
    BaseChartDTO,
)


class ScatterPlotDTO(BaseChartDTO):
    """Pydantic DTO for scatter plot views (``type="scatter_plot"``, supports palettes)."""

    supports_palette: ClassVar[bool] = True
    type: Literal["scatter_plot"]


class ScatterPlotComponent(BaseChartComponent[ScatterPlotDTO]):
    """Vega-Lite scatter plot with enlarged hover hit targets and palette support.

    Fields:
        component_type: ``"scatter_plot"``.
        dto_model: ``ScatterPlotDTO``.
        deduplicate_nominal_x: ``False``.
    """

    component_type: ClassVar[str] = "scatter_plot"
    dto_model: ClassVar[type[BaseComponentDTO]] = ScatterPlotDTO
    deduplicate_nominal_x: ClassVar[bool] = False

    def point_limit(self) -> int:
        """Limit plotted scatter points based on card area.

        Returns:
            Maximum number of points (180..700).
        """
        width = max(1, self.dto.layout.width)
        height = max(120, self.dto.layout.height)
        return max(180, min(700, width * height // 5))

    def build_spec(
        self,
        plot_df: pd.DataFrame,
        encoding: dict[str, Any],
        tooltip: list[dict[str, Any]],
        available_height: int,
    ) -> dict[str, Any]:
        """Build the scatter-plot Vega-Lite spec with an invisible enlarged hover layer.

        Args:
            plot_df: Normalized chart DataFrame (unused by scatter layers).
            encoding: Shared Vega-Lite ``x``, ``y``, and ``color`` encodings.
            tooltip: Vega-Lite tooltip field definitions.
            available_height: Inner chart height in pixels.

        Returns:
            Two-layer Vega-Lite specification dict.
        """
        del plot_df
        hover = {
            "name": "hover",
            "select": {
                "type": "point",
                "nearest": True,
                "on": "pointerover",
                "clear": "pointerout",
            },
        }
        spec = self._base_spec(available_height)
        spec["layer"] = [
            {
                "mark": {"type": "point", "filled": True},
                "encoding": {
                    **encoding,
                    "size": {
                        "condition": {"param": "hover", "empty": False, "value": 150},
                        "value": 64,
                    },
                    "opacity": {
                        "condition": {"param": "hover", "empty": False, "value": 1},
                        "value": 0.72,
                    },
                },
            },
            {
                "params": [hover],
                "mark": {
                    "type": "point",
                    "filled": True,
                    "size": 420,
                    "opacity": 0.001,
                },
                "encoding": {
                    "x": encoding["x"],
                    "y": encoding["y"],
                    "tooltip": tooltip,
                },
            },
        ]
        return spec
