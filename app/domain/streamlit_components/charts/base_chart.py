import re
from abc import abstractmethod
from textwrap import dedent
from typing import Any, ClassVar, Literal, Self

import pandas as pd
import streamlit as st
from pydantic import Field, field_validator, model_validator

from app.domain.streamlit_components.base_component import BaseComponent
from app.domain.streamlit_components.base_dto import (
    Aggregation,
    BaseComponentDTO,
    SortOrder,
)
from app.domain.streamlit_components.contexts import ExportContext, PreviewContext
from app.domain.streamlit_components.data_helpers import (
    axis_tick_values,
    downsample_frame,
    infer_x_type,
    prepare_chart_data,
)


class BaseChartDTO(BaseComponentDTO):
    """Base Pydantic DTO shared by all Vega-Lite chart components.

    Fields:
        x, y: Horizontal and vertical dataset column names.
        aggregation, sort, sort_by: Optional grouping and ordering settings.
        color, color_mode, palette: Solid color or data-driven palette settings.
        axis_label_font_size, axis_label_color, axis_title_font_size, axis_title_color: Axis typography.
        supports_palette: Class flag controlling whether gradient/categorical modes are valid.
    """

    supports_palette: ClassVar[bool] = False

    x: str
    y: str
    aggregation: Aggregation = "none"
    sort: SortOrder = "none"
    sort_by: Literal["x", "y"] = Field(default="x", alias="sortBy")
    color: str = Field(default="#3b82f6", pattern=r"^#[0-9a-fA-F]{6}$")
    color_mode: Literal["solid", "gradient", "categorical"] = Field(
        default="solid", alias="colorMode"
    )
    palette: list[str] = Field(
        default_factory=lambda: ["#0ea5e9", "#3b82f6", "#6366f1", "#8b5cf6"],
        min_length=2,
        max_length=8,
    )
    axis_label_font_size: int = Field(
        default=11, alias="axisLabelFontSize", ge=8, le=24
    )
    axis_label_color: str = Field(
        default="#94a3b8", alias="axisLabelColor", pattern=r"^#[0-9a-fA-F]{6}$"
    )
    axis_title_font_size: int = Field(
        default=12, alias="axisTitleFontSize", ge=8, le=24
    )
    axis_title_color: str = Field(
        default="#94a3b8", alias="axisTitleColor", pattern=r"^#[0-9a-fA-F]{6}$"
    )

    @field_validator("palette")
    @classmethod
    def palette_colors_must_be_hex(cls, colors: list[str]) -> list[str]:
        """Validate that every palette entry is a ``#RRGGBB`` hex color.

        Args:
            colors: List of hex color strings from the schema.

        Returns:
            Validated list of hex color strings.
        """
        if any(not re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in colors):
            raise ValueError("Palette colors must use #RRGGBB format")
        return colors

    @model_validator(mode="after")
    def palette_mode_must_match_chart_type(self) -> Self:
        """Ensure non-solid color modes are only used on charts that support palettes.

        Returns:
            Validated chart DTO instance.
        """
        if not self.supports_palette and self.color_mode != "solid":
            raise ValueError(
                "Data-driven palettes are supported for bar and scatter charts"
            )
        return self


class BaseChartComponent[TChartDto: BaseChartDTO = BaseChartDTO](
    BaseComponent[TChartDto]
):
    """Base class for Vega-Lite chart components (preview rendering and export codegen).

    Fields:
        min_height: Minimum readable chart height (120 px).
        deduplicate_nominal_x: Whether duplicate nominal X labels receive ``" · N"`` suffixes.
    """

    min_height: ClassVar[int] = 120
    deduplicate_nominal_x: ClassVar[bool] = True

    def point_limit(self) -> int:
        """Return max plotted rows scaled to card size.

        Returns:
            Maximum number of points kept after downsampling.
        """
        width = max(1, self.dto.layout.width)
        height = max(120, self.dto.layout.height)
        return max(120, min(600, width * height // 4))

    def color_encoding(self) -> dict[str, Any]:
        """Build Vega-Lite color encoding (solid, gradient, or categorical palette).

        Returns:
            Vega-Lite ``color`` encoding dict.
        """
        mode = self.dto.color_mode
        palette = self.dto.palette
        # `supports_palette` lives on the DTO class so validation and rendering share one flag.
        if mode == "gradient" and self.dto.supports_palette:
            return {
                "field": "y",
                "type": "quantitative",
                "scale": {"range": palette},
                "legend": None,
            }
        if mode == "categorical" and self.dto.supports_palette:
            return {
                "field": "label",
                "type": "nominal",
                "scale": {"range": palette},
                "legend": None,
            }
        return {"value": self.dto.color}

    def prepare_plot_frame(self, dataframe: Any) -> tuple[pd.DataFrame, str]:
        """Aggregate, sort, downsample, and normalize DataFrame columns for Vega-Lite.

        Args:
            dataframe: Filtered source pandas DataFrame.

        Returns:
            Tuple of ``(plot_df, x_type)`` where ``plot_df`` has ``x``, ``y``, and
            ``label`` columns and ``x_type`` is ``"nominal"``, ``"quantitative"``,
            or ``"temporal"``.
        """
        x = self.dto.x
        y = self.dto.y
        aggregation = self.dto.aggregation
        sort_order = self.dto.sort
        sort_by = self.dto.sort_by

        same_column = bool(x and x == y)
        if same_column:
            if x not in dataframe.columns:
                raise KeyError(x)
            source = dataframe[x].dropna()
            source_df: Any = pd.DataFrame({"__x": source, "__y": source})
            x_col, y_col = "__x", "__y"
        else:
            source_df = dataframe
            x_col, y_col = x, y

        chart_df = prepare_chart_data(
            source_df, x_col, y_col, aggregation, sort_order, sort_by
        )
        if chart_df.empty:
            return chart_df, "nominal"

        chart_df = downsample_frame(chart_df, self.point_limit()).copy()
        x_type = infer_x_type(chart_df[x_col], x, self.component_type)
        if x_type == "temporal":
            chart_df[x_col] = pd.to_datetime(chart_df[x_col], errors="coerce")
            chart_df = chart_df.dropna(subset=[x_col])

        plot_df = pd.DataFrame(
            {"x": chart_df[x_col], "y": chart_df[y_col].astype(float)}
        )
        plot_df["label"] = plot_df["x"].astype(str)
        if not same_column and x_type == "nominal" and self.deduplicate_nominal_x:
            counts: dict[str, int] = {}
            labels: list[str] = []
            for value in plot_df["label"]:
                seen = counts.get(value, 0) + 1
                counts[value] = seen
                labels.append(value if seen == 1 else f"{value} · {seen}")
            plot_df["x"] = labels
        return plot_df, x_type

    def _base_spec(
        self, available_height: int, *, theme: str = "dark"
    ) -> dict[str, Any]:
        """Build the common Vega-Lite sizing, padding, and theme-aware axis config.

        Args:
            available_height: Inner chart container height in pixels.
            theme: Active dashboard theme (``"dark"`` or ``"light"``).

        Returns:
            Base Vega-Lite specification dictionary.
        """
        axis_color = "#cbd5e1" if theme == "light" else "#334155"
        return {
            "height": max(120, available_height),
            "autosize": {"type": "fit", "contains": "padding", "resize": True},
            "padding": {"top": 4, "right": 4, "bottom": 4, "left": 4},
            "config": {
                "background": "transparent",
                "view": {"stroke": None},
                "axis": {"domainColor": axis_color, "tickColor": axis_color},
            },
        }

    def _series_hover_layers(
        self,
        mark: dict[str, Any],
        encoding: dict[str, Any],
        tooltip: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Assemble the primary series layer plus interactive vertical hover rule and point.

        Args:
            mark: Vega-Lite mark definition for the main series (line or area).
            encoding: Shared ``x``, ``y``, and ``color`` Vega-Lite encoding dict.
            tooltip: Vega-Lite tooltip field definitions.

        Returns:
            Three-element list of Vega-Lite layer specifications.
        """
        hover = {
            "name": "hover",
            "select": {
                "type": "point",
                "encodings": ["x"],
                "nearest": True,
                "on": "pointerover",
                "clear": "pointerout",
            },
        }
        return [
            {"mark": mark, "encoding": encoding},
            {
                "params": [hover],
                "mark": {"type": "rule", "color": "#64748b", "strokeWidth": 1},
                "encoding": {
                    "x": encoding["x"],
                    "opacity": {
                        "condition": {"param": "hover", "empty": False, "value": 0.75},
                        "value": 0,
                    },
                    "tooltip": tooltip,
                },
            },
            {
                "transform": [{"filter": {"param": "hover", "empty": False}}],
                "mark": {
                    "type": "point",
                    "filled": True,
                    "size": 125,
                    "stroke": "#f8fafc",
                    "strokeWidth": 1.5,
                },
                "encoding": {
                    "x": encoding["x"],
                    "y": encoding["y"],
                    "color": encoding["color"],
                },
            },
        ]

    @abstractmethod
    def build_spec(
        self,
        plot_df: pd.DataFrame,
        encoding: dict[str, Any],
        tooltip: list[dict[str, Any]],
        available_height: int,
    ) -> dict[str, Any]:
        """Assemble the Vega-Lite specification for this concrete chart subclass.

        Args:
            plot_df: Normalized DataFrame with ``x``, ``y``, and ``label`` columns.
            encoding: Shared ``x``, ``y``, and ``color`` Vega-Lite encoding dict.
            tooltip: Vega-Lite tooltip field definitions.
            available_height: Inner chart container height in pixels.

        Returns:
            Complete Vega-Lite specification dictionary ready for ``st.vega_lite_chart``.
        """

    def render_preview(self, ctx: PreviewContext) -> None:
        """Render the chart heading and Vega-Lite plot in live preview.

        Args:
            ctx: Runtime preview context with ``filtered_df`` and ``content_height``.
        """
        if self.dto.title:
            st.markdown(f"**{self.dto.title}**")
        if ctx.filtered_df is None:
            st.info("Нет данных для отображения.")
            return
        try:
            plot_df, x_type = self.prepare_plot_frame(ctx.filtered_df)
        except KeyError as error:
            st.warning(f"В источнике данных нет поля: {str(error).strip(chr(39))}.")
            return
        except (ValueError, TypeError, AttributeError) as error:
            st.warning(f"Проверьте настройки графика: {error}")
            return
        if plot_df.empty:
            st.info("Нет данных для отображения.")
            return

        x_field = self.dto.x
        y_field = self.dto.y
        layout_width = self.dto.layout.width
        x_axis: dict[str, Any] = {
            "labelColor": self.dto.axis_label_color,
            "labelFontSize": self.dto.axis_label_font_size,
            "titleColor": self.dto.axis_title_color,
            "titleFontSize": self.dto.axis_title_font_size,
            "grid": False,
            "labelOverlap": "greedy",
            "labelLimit": 110,
            "labelAngle": -35 if x_type == "nominal" and len(plot_df) > 6 else 0,
        }
        if x_type == "nominal":
            x_axis["values"] = axis_tick_values(plot_df["x"].tolist(), layout_width)
        elif x_type == "temporal":
            x_axis.update(
                {"format": "%d.%m.%Y", "tickCount": max(3, min(10, layout_width))}
            )

        tooltip = [
            {"field": "label", "type": "nominal", "title": x_field},
            {"field": "y", "type": "quantitative", "title": y_field, "format": ",.2f"},
        ]
        theme = str(ctx.schema.get("dashboard", {}).get("theme", "dark"))
        grid_color = "#e2e8f0" if theme == "light" else "#1f2937"
        grid_opacity = 0.9 if theme == "light" else 0.75
        encoding = {
            "x": {
                "field": "x",
                "type": x_type,
                "title": x_field,
                "sort": None,
                "axis": x_axis,
            },
            "y": {
                "field": "y",
                "type": "quantitative",
                "title": y_field,
                "axis": {
                    "labelColor": self.dto.axis_label_color,
                    "labelFontSize": self.dto.axis_label_font_size,
                    "titleColor": self.dto.axis_title_color,
                    "titleFontSize": self.dto.axis_title_font_size,
                    "gridColor": grid_color,
                    "gridOpacity": grid_opacity,
                },
            },
            "color": self.color_encoding(),
        }
        spec = self.build_spec(plot_df, encoding, tooltip, ctx.content_height)
        axis_color = "#cbd5e1" if theme == "light" else "#334155"
        spec.setdefault("config", {})["axis"] = {
            "domainColor": axis_color,
            "tickColor": axis_color,
        }
        st.vega_lite_chart(plot_df, spec, width="stretch", theme=None)

    def generate_code(self, ctx: ExportContext) -> list[str]:
        """Generate inline pandas data prep followed by a compact ``render_vega_chart`` call.

        Args:
            ctx: Export context with DataFrame variable names and helper tracking.

        Returns:
            List of unindented Python statement lines for the exported ``app.py``.
        """
        aggregation = self.dto.aggregation
        ctx.helpers.add("render_vega_chart")
        ctx.chart_types.add(self.component_type)
        if aggregation != "count":
            ctx.helpers.add("to_numeric_series")

        lines: list[str] = []
        if self.dto.title:
            lines.append(f"st.markdown({f'**{self.dto.title}**'!r})")

        df_var = ctx.filtered_var(self.dto.dataset_id)
        if not df_var:
            lines.append("st.info('Нет данных для отображения.')")
            return lines

        x = self.dto.x
        y = self.dto.y
        sort_order = self.dto.sort
        sort_by = self.dto.sort_by
        layout_width = self.dto.layout.width
        height = max(120, ctx.content_height)

        if x == y:
            x_col, y_col = "__x", "__y"
            lines.extend(
                dedent(f"""\
                    if {x!r} not in {df_var}.columns:
                        st.warning({f"В источнике данных нет поля: {x}."!r})
                    else:
                        _series = {df_var}[{x!r}].dropna()
                        chart_df = pd.DataFrame({{'__x': _series, '__y': _series}})""").splitlines()
            )
        else:
            x_col, y_col = x, y
            lines.extend(
                dedent(f"""\
                    _missing = [col for col in ({x!r}, {y!r}) if col not in {df_var}.columns]
                    if _missing:
                        st.warning(f"В источнике данных нет поля: {{', '.join(_missing)}}.")
                    else:
                        chart_df = {df_var}[[{x!r}, {y!r}]].dropna().copy()""").splitlines()
            )

        if aggregation != "count":
            lines.append(
                f"    chart_df[{y_col!r}] = to_numeric_series(chart_df[{y_col!r}])"
            )
            lines.append(f"    chart_df = chart_df.dropna(subset=[{y_col!r}])")
        if aggregation != "none":
            lines.append(
                f"    chart_df = chart_df.groupby({x_col!r}, as_index=False, dropna=False, sort=False)[{y_col!r}].agg({aggregation!r})"
            )
        if sort_order != "none":
            target = y_col if sort_by == "y" else x_col
            lines.append(
                f"    chart_df = chart_df.sort_values(by={target!r}, ascending={(sort_order == 'asc')!r}, kind='stable')"
            )

        args = [
            "chart_df",
            f"x_col={x_col!r}",
            f"y_col={y_col!r}",
            f"x_title={x!r}",
            f"y_title={y!r}",
            f"chart_type={self.component_type!r}",
            f"height={height!r}",
            f"layout_width={layout_width!r}",
            f"point_limit={self.point_limit()!r}",
        ]
        color_mode = self.dto.color_mode
        color = self.dto.color
        if color_mode != "solid" and self.dto.supports_palette:
            args.append(f"color_mode={color_mode!r}")
            args.append(f"palette={self.dto.palette!r}")
        elif color != "#3b82f6":
            args.append(f"color={color!r}")

        optional_axis = [
            ("axis_label_color", self.dto.axis_label_color, "#94a3b8"),
            ("axis_label_size", self.dto.axis_label_font_size, 11),
            ("axis_title_color", self.dto.axis_title_color, "#94a3b8"),
            ("axis_title_size", self.dto.axis_title_font_size, 12),
        ]
        for param, val, default in optional_axis:
            if val != default:
                args.append(f"{param}={val!r}")

        lines.append("    render_vega_chart(")
        lines.extend(f"        {arg}," for arg in args)
        lines.append("    )")
        return lines
