from typing import Any, ClassVar, Literal

import pandas as pd

from app.domain.streamlit_components.base_dto import BaseComponentDTO
from app.domain.streamlit_components.charts.base_chart import (
    BaseChartComponent,
    BaseChartDTO,
)


class LineChartDTO(BaseChartDTO):
    """Pydantic DTO for line chart views (``type="line_chart"``, solid color)."""

    supports_palette: ClassVar[bool] = False
    type: Literal["line_chart"]


class LineChartComponent(BaseChartComponent[LineChartDTO]):
    """Vega-Lite line chart with vertical hover crosshair and active point highlight.

    Fields:
        component_type: ``"line_chart"``.
        dto_model: ``LineChartDTO``.
    """

    component_type: ClassVar[str] = "line_chart"
    dto_model: ClassVar[type[BaseComponentDTO]] = LineChartDTO

    def build_spec(
        self,
        plot_df: pd.DataFrame,
        encoding: dict[str, Any],
        tooltip: list[dict[str, Any]],
        available_height: int,
    ) -> dict[str, Any]:
        """Build the line-chart Vega-Lite spec with point markers on small series.

        Args:
            plot_df: Normalized chart DataFrame used to toggle point markers (``<= 80`` rows).
            encoding: Shared Vega-Lite ``x``, ``y``, and ``color`` encodings.
            tooltip: Vega-Lite tooltip field definitions.
            available_height: Inner chart height in pixels.

        Returns:
            Layered Vega-Lite specification dict.
        """
        mark = {"type": "line", "point": len(plot_df) <= 80, "strokeWidth": 2.5}
        spec = self._base_spec(available_height)
        spec["layer"] = self._series_hover_layers(mark, encoding, tooltip)
        return spec
