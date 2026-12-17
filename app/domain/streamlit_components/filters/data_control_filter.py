from textwrap import dedent
from typing import Any, ClassVar, Literal

import pandas as pd
import streamlit as st
from pydantic import Field

from app.domain.streamlit_components.base_dto import BaseComponentDTO
from app.domain.streamlit_components.contexts import ExportContext, PreviewContext
from app.domain.streamlit_components.data_helpers import format_metric, numeric_series
from app.domain.streamlit_components.filters.base_filter import BaseFilterComponent


class DataControlFilterDTO(BaseComponentDTO):
    """Pydantic DTO for numeric range, date interval, and boolean toggle filters.

    Fields:
        type: Discriminator fixed to ``"data_control"``.
        field: Dataset column targeted by the control.
        scope: Filter scope (``"global"``).
        control_type: Control variant (``"range"``, ``"date"``, or ``"toggle"``).
    """

    type: Literal["data_control"]
    field: str
    scope: Literal["global"] = "global"
    control_type: Literal["range", "date", "toggle"] = Field(
        default="range", alias="controlType"
    )


class DataControlFilterComponent(BaseFilterComponent[DataControlFilterDTO]):
    """Numeric range slider, date interval picker, or boolean toggle filter.

    Fields:
        component_type: ``"data_control"``.
        dto_model: ``DataControlFilterDTO``.
    """

    component_type: ClassVar[str] = "data_control"
    dto_model: ClassVar[type[BaseComponentDTO]] = DataControlFilterDTO

    def custom_css(self, key_class: str) -> list[str]:
        """Apply horizontal alignment to control labels and toggle widgets.

        Args:
            key_class: Container CSS class name.

        Returns:
            List of CSS rule lines scoped to this control widget.
        """
        align = self.dto.content_alignment
        flex_align = {
            "left": "flex-start",
            "center": "center",
            "right": "flex-end",
        }.get(align, "flex-start")
        return [
            f'.{key_class} [data-testid="stWidgetLabel"] {{',
            "  width: 100%;",
            f"  justify-content: {flex_align} !important;",
            f"  text-align: {align} !important;",
            "}",
            f'.{key_class} [data-testid="stCheckbox"] {{',
            "  width: 100%;",
            f"  justify-content: {flex_align} !important;",
            "}",
        ]

    def automatic_height(self) -> int:
        """Estimate natural pixel height for a slider, date picker, or toggle widget.

        Returns:
            Estimated pixel height including top and bottom padding.
        """
        padding = max(0, self.dto.padding) * 2
        return 72 + padding

    def apply_filter(self, source_df: Any, filtered_df: Any) -> Any:
        """Apply the active slider, date interval, or toggle state to ``filtered_df``.

        Args:
            source_df: Unfiltered source DataFrame used to check field presence.
            filtered_df: Incrementally filtered DataFrame.

        Returns:
            Filtered pandas DataFrame.
        """
        field = self.dto.field
        if field not in source_df.columns:
            return filtered_df
        selected = st.session_state.get(self.state_key())
        control_type = self.dto.control_type
        if (
            control_type == "range"
            and isinstance(selected, (tuple, list))
            and len(selected) == 2
        ):
            return filtered_df[
                numeric_series(filtered_df[field]).between(selected[0], selected[1])
            ]
        if (
            control_type == "date"
            and isinstance(selected, (tuple, list))
            and len(selected) == 2
        ):
            dates = pd.to_datetime(filtered_df[field], errors="coerce").dt.date
            return filtered_df[dates.between(selected[0], selected[1])]
        if control_type == "toggle" and selected:
            return filtered_df[filtered_df[field].astype(bool)]
        return filtered_df

    def render_preview(self, ctx: PreviewContext) -> None:
        """Render the slider, date picker, or toggle widget in live preview.

        Args:
            ctx: Runtime preview context providing ``source_df``.
        """
        dataframe = ctx.source_df
        field = self.dto.field
        if dataframe is None or field not in dataframe.columns:
            st.warning("Выбранное поле не найдено.")
            return

        title = self.dto.title.strip()
        label = title or field
        visibility: Any = "visible" if title else "collapsed"
        key = self.state_key()
        control_type = self.dto.control_type

        if control_type == "range":
            values = numeric_series(dataframe[field]).dropna()
            if values.empty:
                st.warning("В поле нет числовых значений.")
                return
            minimum, maximum = float(values.min()), float(values.max())
            if minimum == maximum:
                st.caption(format_metric(minimum))
                return
            current = st.session_state.get(key)
            if not isinstance(current, (tuple, list)) or len(current) != 2:
                st.session_state[key] = (minimum, maximum)
            st.slider(label, minimum, maximum, key=key, label_visibility=visibility)
        elif control_type == "date":
            values = pd.to_datetime(dataframe[field], errors="coerce").dropna()
            if values.empty:
                st.warning("В поле нет дат.")
                return
            minimum, maximum = values.min().date(), values.max().date()
            current = st.session_state.get(key)
            if not isinstance(current, (tuple, list)) or len(current) != 2:
                st.session_state[key] = (minimum, maximum)
            st.date_input(
                label,
                key=key,
                min_value=minimum,
                max_value=maximum,
                label_visibility=visibility,
            )
        else:
            st.toggle(label, key=key, label_visibility=visibility)

    def generate_filter_code(
        self,
        ctx: ExportContext,
        source_var: str,
        filtered_var: str,
    ) -> list[str]:
        """Generate readable Python code applying this control's state to ``filtered_var``.

        Args:
            ctx: Export context; records helper names such as ``to_numeric_series``.
            source_var: Variable name holding the unfiltered DataFrame.
            filtered_var: Variable name holding the filtered DataFrame to update.

        Returns:
            List of unindented Python lines.
        """
        field = self.dto.field
        key = self.state_key()
        control_type = self.dto.control_type

        if control_type == "range":
            ctx.helpers.add("to_numeric_series")
            return dedent(f"""\
                if {field!r} in {source_var}.columns:
                    _range_val = st.session_state.get({key!r})
                    if isinstance(_range_val, (tuple, list)) and len(_range_val) == 2:
                        _numeric = to_numeric_series({filtered_var}[{field!r}])
                        {filtered_var} = {filtered_var}[_numeric.between(_range_val[0], _range_val[1])]""").splitlines()

        if control_type == "date":
            return dedent(f"""\
                if {field!r} in {source_var}.columns:
                    _date_val = st.session_state.get({key!r})
                    if isinstance(_date_val, (tuple, list)) and len(_date_val) == 2:
                        _dates = pd.to_datetime({filtered_var}[{field!r}], errors='coerce').dt.date
                        {filtered_var} = {filtered_var}[_dates.between(_date_val[0], _date_val[1])]""").splitlines()

        return dedent(f"""\
            if {field!r} in {source_var}.columns and st.session_state.get({key!r}):
                {filtered_var} = {filtered_var}[{filtered_var}[{field!r}].astype(bool)]""").splitlines()

    def generate_code(self, ctx: ExportContext) -> list[str]:
        """Generate readable Streamlit code for only the configured control variant.

        Args:
            ctx: Export context; records the helper names the generated code needs.

        Returns:
            Generated Python source lines.
        """
        source_var = ctx.source_var(self.dto.dataset_id)
        if not source_var:
            return ["st.warning('Выбранное поле не найдено.')"]

        field = self.dto.field
        key = self.state_key()
        title = self.dto.title.strip()
        label = title or field
        visibility = "visible" if title else "collapsed"
        control_type = self.dto.control_type

        if control_type == "range":
            ctx.helpers.update({"to_numeric_series", "format_metric"})
            return dedent(f"""\
                if {field!r} not in {source_var}.columns:
                    st.warning('Выбранное поле не найдено.')
                else:
                    _values = to_numeric_series({source_var}[{field!r}]).dropna()
                    if _values.empty:
                        st.warning('В поле нет числовых значений.')
                    else:
                        _min_val, _max_val = float(_values.min()), float(_values.max())
                        if _min_val == _max_val:
                            st.caption(format_metric(_min_val))
                        else:
                            _current = st.session_state.get({key!r})
                            if not isinstance(_current, (tuple, list)) or len(_current) != 2:
                                st.session_state[{key!r}] = (_min_val, _max_val)
                            st.slider({label!r}, _min_val, _max_val, key={key!r}, label_visibility={visibility!r})""").splitlines()

        if control_type == "date":
            return dedent(f"""\
                if {field!r} not in {source_var}.columns:
                    st.warning('Выбранное поле не найдено.')
                else:
                    _values = pd.to_datetime({source_var}[{field!r}], errors='coerce').dropna()
                    if _values.empty:
                        st.warning('В поле нет дат.')
                    else:
                        _min_date, _max_date = _values.min().date(), _values.max().date()
                        _current = st.session_state.get({key!r})
                        if not isinstance(_current, (tuple, list)) or len(_current) != 2:
                            st.session_state[{key!r}] = (_min_date, _max_date)
                        st.date_input({label!r}, key={key!r}, min_value=_min_date, max_value=_max_date, label_visibility={visibility!r})""").splitlines()

        return dedent(f"""\
            if {field!r} not in {source_var}.columns:
                st.warning('Выбранное поле не найдено.')
            else:
                st.toggle({label!r}, key={key!r}, label_visibility={visibility!r})""").splitlines()
