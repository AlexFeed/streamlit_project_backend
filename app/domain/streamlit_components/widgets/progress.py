from typing import ClassVar, Literal, Self

import streamlit as st
from pydantic import Field, model_validator

from app.domain.streamlit_components.base_component import BaseCompactComponent
from app.domain.streamlit_components.base_dto import BaseComponentDTO
from app.domain.streamlit_components.contexts import ExportContext, PreviewContext
from app.domain.streamlit_components.data_helpers import calculate_metric, format_metric


class ProgressDTO(BaseComponentDTO):
    """Pydantic DTO for aggregated progress-bar KPI indicators.

    Fields:
        type: Discriminator fixed to ``"progress"``.
        field: Dataset column aggregated into the progress value.
        aggregation: Aggregation mode (``sum``, ``mean``, ``count``, ``min``, ``max``).
        minimum, maximum: Lower and upper progress bounds (``maximum > minimum``).
        show_value: Whether to show the formatted value alongside the bar.
        color: Hex fill color (``#RRGGBB``).
    """

    type: Literal["progress"]
    field: str
    aggregation: Literal["sum", "mean", "count", "min", "max"] = "mean"
    minimum: float = 0
    maximum: float = 100
    show_value: bool = Field(default=True, alias="showValue")
    color: str = Field(default="#10b981", pattern=r"^#[0-9a-fA-F]{6}$")

    @model_validator(mode="after")
    def maximum_must_exceed_minimum(self) -> Self:
        """Ensure ``maximum`` is strictly greater than ``minimum``.

        Returns:
            Validated ``ProgressDTO`` instance.
        """
        if self.maximum <= self.minimum:
            raise ValueError("Progress maximum must be greater than minimum")
        return self


class ProgressComponent(BaseCompactComponent[ProgressDTO]):
    """Native ``st.progress`` bar displaying an aggregated value within ``[minimum, maximum]``.

    Fields:
        component_type: ``"progress"``.
        dto_model: ``ProgressDTO``.
    """

    component_type: ClassVar[str] = "progress"
    dto_model: ClassVar[type[BaseComponentDTO]] = ProgressDTO

    def automatic_height(self) -> int:
        """Estimate natural pixel height for the progress bar card.

        Returns:
            Estimated pixel height including optional title and card padding.
        """
        padding = max(0, self.dto.padding) * 2
        title_height = 22 if self.dto.title.strip() else 0
        return 58 + title_height + padding

    def custom_css(self, key_class: str) -> list[str]:
        """Color the progress bar fill and apply horizontal text alignment.

        Args:
            key_class: Container CSS class name.

        Returns:
            List of CSS rule lines scoped to this progress widget.
        """
        color = self.dto.color
        align = self.dto.content_alignment
        return [
            f'.{key_class} [data-testid="stMarkdownContainer"],',
            f'.{key_class} [data-testid="stProgress"] {{',
            f"  text-align: {align} !important;",
            "}",
            f'.{key_class} [data-testid="stProgressBar"] [role="progressbar"] > div {{',
            f"  background-color: {color} !important;",
            "}",
            f'.{key_class} [data-testid="stProgressBar"] > div > div {{',
            f"  background-color: {color} !important;",
            "}",
        ]

    def render_preview(self, ctx: PreviewContext) -> None:
        """Compute the progress ratio and render ``st.progress`` in live preview.

        Args:
            ctx: Preview context holding the filtered DataFrame.
        """
        field = self.dto.field
        aggregation = self.dto.aggregation
        if ctx.filtered_df is None:
            st.warning("Проверьте поле и агрегацию прогресса.")
            return
        try:
            value = float(calculate_metric(ctx.filtered_df, field, aggregation))
        except KeyError, ValueError, TypeError:
            st.warning("Проверьте поле и агрегацию прогресса.")
            return

        minimum = self.dto.minimum
        maximum = self.dto.maximum
        if maximum <= minimum:
            st.warning("Максимум прогресса должен быть больше минимума.")
            return

        if title := self.dto.title.strip():
            st.markdown(f"**{title}**")
        ratio = max(0.0, min(1.0, (value - minimum) / (maximum - minimum)))
        text = format_metric(value) if self.dto.show_value else None
        width: Literal["content", "stretch"] | int = self.dto.content_width
        # st.progress rejects "content" with StreamlitInvalidWidthError.
        if width == "content":
            width = 280
        st.progress(ratio, text=text, width=width)

    def generate_code(self, ctx: ExportContext) -> list[str]:
        """Generate inline ratio calculation and a direct ``st.progress`` call.

        Args:
            ctx: Export context providing helper registration and dataset variables.

        Returns:
            Python source lines (without indentation) for this component.
        """
        field = self.dto.field
        aggregation = self.dto.aggregation
        show_value = self.dto.show_value
        if aggregation != "count":
            ctx.helpers.add("to_numeric_series")
        if show_value:
            ctx.helpers.add("format_metric")

        df_var = ctx.filtered_var(self.dto.dataset_id)
        if not df_var or not field:
            return ["st.warning('Проверьте поле и агрегацию прогресса.')"]

        minimum = self.dto.minimum
        maximum = self.dto.maximum
        width: str | int = self.dto.content_width
        if width == "content":
            width = 280

        if maximum <= minimum:
            return ["st.warning('Максимум прогресса должен быть больше минимума.')"]

        title = self.dto.title.strip()
        lines: list[str] = []
        if title:
            lines.append(f"st.markdown({f'**{title}**'!r})")

        if aggregation == "count":
            calc_lines = [f"    _value = float({df_var}[{field!r}].count())"]
        else:
            calc_lines = [
                f"    _values = to_numeric_series({df_var}[{field!r}]).dropna()",
                f"    _raw = _values.agg({aggregation!r}) if not _values.empty else 0",
                "    _value = float(_raw.item() if hasattr(_raw, 'item') else _raw)",
            ]
        text_expr = "format_metric(_value)" if show_value else "None"

        lines.extend(
            [
                f"if {field!r} not in {df_var}.columns:",
                "    st.warning('Проверьте поле и агрегацию прогресса.')",
                "else:",
                *calc_lines,
                f"    _ratio = max(0.0, min(1.0, (_value - {minimum!r}) / ({maximum!r} - {minimum!r})))",
                f"    st.progress(_ratio, text={text_expr}, width={width!r})",
            ]
        )
        return lines
