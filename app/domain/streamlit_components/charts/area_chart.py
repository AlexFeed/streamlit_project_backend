from typing import Any, ClassVar, Literal

import pandas as pd

from app.domain.streamlit_components.base_dto import BaseComponentDTO
from app.domain.streamlit_components.charts.base_chart import (
    BaseChartComponent,
    BaseChartDTO,
)


class AreaChartDTO(BaseChartDTO):
    """Pydantic DTO for area chart views (``type="area_chart"``, solid color)."""

    supports_palette: ClassVar[bool] = False
    type: Literal["area_chart"]


class AreaChartComponent(BaseChartComponent[AreaChartDTO]):
    """Vega-Lite translucent area chart with line stroke and hover crosshair.

    Fields:
        component_type: ``"area_chart"``.
        dto_model: ``AreaChartDTO``.
    """

    component_type: ClassVar[str] = "area_chart"
    dto_model: ClassVar[type[BaseComponentDTO]] = AreaChartDTO

    def build_spec(
        self,
        plot_df: pd.DataFrame,
        encoding: dict[str, Any],
        tooltip: list[dict[str, Any]],
        available_height: int,
    ) -> dict[str, Any]:
        """Build the translucent area-chart Vega-Lite spec with hover layers.

        Args:
            plot_df: Normalized chart DataFrame (unused by area mark).
            encoding: Shared Vega-Lite ``x``, ``y``, and ``color`` encodings.
            tooltip: Vega-Lite tooltip field definitions.
            available_height: Inner chart height in pixels.

        Returns:
            Layered Vega-Lite specification dict.
        """
        del plot_df
        mark = {"type": "area", "line": True, "opacity": 0.3}
        spec = self._base_spec(available_height)
        spec["layer"] = self._series_hover_layers(mark, encoding, tooltip)
        return spec
