from typing import ClassVar, Literal

import streamlit as st

from app.domain.streamlit_components.base_component import BaseCompactComponent
from app.domain.streamlit_components.base_dto import BaseComponentDTO
from app.domain.streamlit_components.contexts import ExportContext, PreviewContext
from app.domain.streamlit_components.data_helpers import calculate_metric, format_metric


class MetricDTO(BaseComponentDTO):
    """Pydantic DTO for scalar KPI metric cards.

    Fields:
        type: Discriminator fixed to ``"metric"``.
        field: Dataset column aggregated into the KPI value.
        description: Optional tooltip text passed as ``st.metric(help=...)``.
        aggregation: Aggregation mode (``sum``, ``mean``, ``count``, ``min``, ``max``).
    """

    type: Literal["metric"]
    field: str
    description: str = ""
    aggregation: Literal["sum", "mean", "count", "min", "max"] = "sum"


class MetricComponent(BaseCompactComponent[MetricDTO]):
    """Native ``st.metric`` KPI card displaying a single aggregated dataset metric.

    Fields:
        component_type: ``"metric"``.
        dto_model: ``MetricDTO``.
    """

    component_type: ClassVar[str] = "metric"
    dto_model: ClassVar[type[BaseComponentDTO]] = MetricDTO

    def automatic_height(self) -> int:
        """Estimate the card height in pixels for auto-height layout.

        Returns:
            Metric widget height plus optional description row and card padding.
        """
        padding = max(0, self.dto.padding) * 2
        # st.metric has its own label/value spacing in addition to our card
        # padding. Reserve the complete widget height so the following grid
        # item cannot start inside the metric card.
        return 58 + (18 if self.dto.description else 0) + padding

    def custom_css(self, key_class: str) -> list[str]:
        """Keep metric numbers on a single non-truncated line and apply horizontal alignment.

        Args:
            key_class: CSS class generated from the component's Streamlit key.

        Returns:
            CSS lines scoped to this component.
        """
        align = self.dto.content_alignment
        flex_align = {
            "left": "flex-start",
            "center": "center",
            "right": "flex-end",
        }.get(align, "flex-start")
        return [
            f'.{key_class} [data-testid="stMetric"] {{',
            "  width: 100%;",
            "  display: flex;",
            "  flex-direction: column;",
            f"  align-items: {flex_align} !important;",
            f"  text-align: {align} !important;",
            "}",
            f'.{key_class} [data-testid="stMetricLabel"],',
            f'.{key_class} [data-testid="stMetricLabel"] > div {{',
            f"  justify-content: {flex_align} !important;",
            f"  text-align: {align} !important;",
            "}",
            f'.{key_class} [data-testid="stMetricValue"],',
            f'.{key_class} [data-testid="stMetricValue"] > div {{',
            f"  justify-content: {flex_align} !important;",
            f"  text-align: {align} !important;",
            "  overflow: visible !important;",
            "  text-overflow: clip !important;",
            "  white-space: nowrap !important;",
            "}",
        ]

    def render_preview(self, ctx: PreviewContext) -> None:
        """Compute the metric scalar and render ``st.metric`` in live preview.

        Args:
            ctx: Preview context holding the filtered DataFrame.
        """
        field = self.dto.field
        aggregation = self.dto.aggregation
        if ctx.filtered_df is None:
            st.warning(field or "Dataset is empty")
            return
        try:
            value = calculate_metric(ctx.filtered_df, field, aggregation)
        except (KeyError, ValueError) as error:
            st.warning(str(error))
            return

        description = self.dto.description.strip()
        title = self.dto.title.strip()
        st.metric(
            label=title or field or "Значение",
            value=format_metric(value),
            help=description or None,
            label_visibility="visible" if title else "collapsed",
            border=False,
            width=self.dto.content_width,
            height="content",
        )

    def generate_code(self, ctx: ExportContext) -> list[str]:
        """Generate inline aggregation and a direct ``st.metric`` call for ``app.py``.

        Args:
            ctx: Export context providing helper registration and dataset variables.

        Returns:
            Python source lines (without indentation) for this component.
        """
        field = self.dto.field
        aggregation = self.dto.aggregation
        ctx.helpers.add("format_metric")
        if aggregation != "count":
            ctx.helpers.add("to_numeric_series")

        df_var = ctx.filtered_var(self.dto.dataset_id)
        if not df_var or not field:
            return [f"st.warning({(field or 'Поле метрики не задано')!r})"]

        description = self.dto.description.strip() or None
        title = self.dto.title.strip()
        label = title or field or "Значение"
        visibility = "visible" if title else "collapsed"
        width = self.dto.content_width

        if aggregation == "count":
            calc_lines = [f"    _value = int({df_var}[{field!r}].count())"]
        else:
            calc_lines = [
                f"    _values = to_numeric_series({df_var}[{field!r}]).dropna()",
                f"    _raw = _values.agg({aggregation!r}) if not _values.empty else 0",
                "    _value = _raw.item() if hasattr(_raw, 'item') else _raw",
            ]

        return [
            f"if {field!r} not in {df_var}.columns:",
            f"    st.warning({field!r})",
            "else:",
            *calc_lines,
            "    st.metric(",
            f"        label={label!r},",
            "        value=format_metric(_value),",
            f"        help={description!r},",
            f"        label_visibility={visibility!r},",
            "        border=False,",
            f"        width={width!r},",
            "        height='content',",
            "    )",
        ]
