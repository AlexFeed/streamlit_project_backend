from typing import Any, ClassVar, Literal

import pandas as pd

from app.domain.streamlit_components.base_dto import BaseComponentDTO
from app.domain.streamlit_components.charts.base_chart import (
    BaseChartComponent,
    BaseChartDTO,
)


class BarChartDTO(BaseChartDTO):
    """Pydantic DTO for bar chart views (``type="bar_chart"``, supports palettes)."""

    supports_palette: ClassVar[bool] = True
    type: Literal["bar_chart"]


class BarChartComponent(BaseChartComponent[BarChartDTO]):
    """Vega-Lite rounded bar chart supporting solid, gradient, and categorical palettes.

    Fields:
        component_type: ``"bar_chart"``.
        dto_model: ``BarChartDTO``.
    """

    component_type: ClassVar[str] = "bar_chart"
    dto_model: ClassVar[type[BaseComponentDTO]] = BarChartDTO

    def point_limit(self) -> int:
        """Limit rendered bars based on grid width so bars stay readable.

        Returns:
            Maximum number of bars (24..100).
        """
        width = max(1, self.dto.layout.width)
        return max(24, min(100, width * 10))

    def build_spec(
        self,
        plot_df: pd.DataFrame,
        encoding: dict[str, Any],
        tooltip: list[dict[str, Any]],
        available_height: int,
    ) -> dict[str, Any]:
        """Build the rounded bar-chart Vega-Lite specification.

        Args:
            plot_df: Normalized chart DataFrame (unused by bar mark).
            encoding: Shared Vega-Lite ``x``, ``y``, and ``color`` encodings.
            tooltip: Vega-Lite tooltip field definitions.
            available_height: Inner chart height in pixels.

        Returns:
            Vega-Lite specification dict for the bar chart.
        """
        del plot_df
        spec = self._base_spec(available_height)
        spec.update(
            {
                "mark": {
                    "type": "bar",
                    "cornerRadiusTopLeft": 5,
                    "cornerRadiusTopRight": 5,
                },
                "encoding": {**encoding, "tooltip": tooltip},
            }
        )
        return spec
