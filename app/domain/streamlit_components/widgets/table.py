from typing import Any, ClassVar, Literal, Self

import pandas as pd
import streamlit as st
from pydantic import Field, model_validator

from app.domain.streamlit_components.base_component import BaseComponent
from app.domain.streamlit_components.base_dto import BaseComponentDTO
from app.domain.streamlit_components.contexts import ExportContext, PreviewContext


class TableDTO(BaseComponentDTO):
    """Pydantic DTO for raw-data and grouped pivot tables.

    Fields:
        type: Discriminator fixed to ``"table"``.
        columns: Visible column names in ``"data"`` mode (empty shows all).
        table_mode: ``"data"`` (raw rows) or ``"pivot"`` (grouped summary).
        row_mode, row_limit: Show ``"all"`` rows or truncate to ``row_limit`` (1..10000).
        hide_index: Whether to hide the DataFrame index column.
        pivot_index, pivot_value, pivot_aggregation: Grouping, value, and agg in ``"pivot"`` mode.
    """

    type: Literal["table"]
    columns: list[str] = Field(default_factory=list)
    table_mode: Literal["data", "pivot"] = Field(default="data", alias="tableMode")
    row_mode: Literal["all", "limit"] = Field(default="limit", alias="rowMode")
    row_limit: int = Field(default=50, alias="rowLimit", ge=1, le=10000)
    hide_index: bool = Field(default=True, alias="hideIndex")
    pivot_index: str = Field(default="", alias="pivotIndex")
    pivot_value: str = Field(default="", alias="pivotValue")
    pivot_aggregation: Literal["sum", "mean", "count", "min", "max"] = Field(
        default="sum", alias="pivotAggregation"
    )

    @model_validator(mode="after")
    def pivot_fields_are_required(self) -> Self:
        """Require both grouping and value fields when ``table_mode == "pivot"``.

        Returns:
            Validated ``TableDTO`` instance.
        """
        if self.table_mode == "pivot" and (
            not self.pivot_index or not self.pivot_value
        ):
            raise ValueError("Pivot tables require both grouping and value fields")
        return self


class TableComponent(BaseComponent[TableDTO]):
    """Interactive ``st.dataframe`` component supporting raw data and pivot tables.

    Fields:
        component_type: ``"table"``.
        dto_model: ``TableDTO``.
        min_width: 3 columns.
        min_height: 120 pixels.
    """

    component_type: ClassVar[str] = "table"
    dto_model: ClassVar[type[BaseComponentDTO]] = TableDTO
    min_width: ClassVar[int] = 3
    min_height: ClassVar[int] = 120

    def render_preview(self, ctx: PreviewContext) -> None:
        """Render the configured data or pivot table in live preview.

        Args:
            ctx: Preview context holding the filtered DataFrame.
        """
        if self.dto.title:
            st.markdown(f"**{self.dto.title}**")

        dataframe: Any = ctx.filtered_df
        if dataframe is None:
            st.warning("Нет данных для таблицы.")
            return

        if self.dto.table_mode == "pivot":
            index_field = self.dto.pivot_index
            value_field = self.dto.pivot_value
            aggregation = self.dto.pivot_aggregation
            if (
                index_field not in dataframe.columns
                or value_field not in dataframe.columns
            ):
                st.warning("Выберите поля для сводной таблицы.")
                return
            if aggregation == "count":
                table_data = (
                    dataframe.groupby(index_field, dropna=False)
                    .size()
                    .reset_index(name=value_field)
                )
            else:
                pivot_src = dataframe[[index_field, value_field]].copy()
                pivot_src[value_field] = pd.to_numeric(
                    pivot_src[value_field], errors="coerce"
                )
                table_data = (
                    pivot_src.dropna(subset=[value_field])
                    .groupby(index_field, dropna=False, as_index=False)[value_field]
                    .agg(aggregation)
                )
        else:
            requested = self.dto.columns
            columns = [c for c in requested if c in dataframe.columns] or list(
                dataframe.columns
            )
            table_data = dataframe.loc[:, columns]

        if self.dto.row_mode == "limit":
            table_data = table_data.head(self.dto.row_limit)

        st.dataframe(
            table_data,
            width="stretch",
            height="content",
            hide_index=self.dto.hide_index,
        )

    def generate_code(self, ctx: ExportContext) -> list[str]:
        """Generate inline pandas code for only the selected table mode (data or pivot).

        Args:
            ctx: Export context providing dataset variable names.

        Returns:
            Python source lines (without indentation) for this component.
        """
        lines: list[str] = []
        if self.dto.title:
            lines.append(f"st.markdown({f'**{self.dto.title}**'!r})")

        df_var = ctx.filtered_var(self.dto.dataset_id)
        if not df_var:
            lines.append("st.warning('Нет данных для таблицы.')")
            return lines

        hide_index = self.dto.hide_index
        limit_line = (
            f"table_df = table_df.head({self.dto.row_limit!r})"
            if self.dto.row_mode == "limit"
            else ""
        )

        if self.dto.table_mode == "pivot":
            idx = self.dto.pivot_index
            val = self.dto.pivot_value
            agg = self.dto.pivot_aggregation
            if agg == "count":
                body_lines = [
                    f"    table_df = {df_var}.groupby({idx!r}, dropna=False).size().reset_index(name={val!r})"
                ]
            else:
                body_lines = [
                    f"    _pivot = {df_var}[[{idx!r}, {val!r}]].copy()",
                    f"    _pivot[{val!r}] = pd.to_numeric(_pivot[{val!r}], errors='coerce')",
                    f"    table_df = _pivot.dropna(subset=[{val!r}]).groupby({idx!r}, dropna=False, as_index=False)[{val!r}].agg({agg!r})",
                ]
            lines.extend(
                [
                    f"if {idx!r} not in {df_var}.columns or {val!r} not in {df_var}.columns:",
                    "    st.warning('Выберите поля для сводной таблицы.')",
                    "else:",
                    *body_lines,
                ]
            )
            if limit_line:
                lines.append(f"    {limit_line}")
            lines.append(
                f"    st.dataframe(table_df, width='stretch', height='content', hide_index={hide_index!r})"
            )
            return lines

        requested = self.dto.columns
        if requested:
            lines.append(
                f"_columns = [c for c in {requested!r} if c in {df_var}.columns] or list({df_var}.columns)"
            )
            lines.append(f"table_df = {df_var}.loc[:, _columns]")
        else:
            lines.append(f"table_df = {df_var}")
        if limit_line:
            lines.append(limit_line)
        lines.append(
            f"st.dataframe(table_df, width='stretch', height='content', hide_index={hide_index!r})"
        )
        return lines
