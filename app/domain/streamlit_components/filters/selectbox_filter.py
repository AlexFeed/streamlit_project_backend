from textwrap import dedent
from typing import Any, ClassVar, Literal

import streamlit as st

from app.domain.streamlit_components.base_dto import (
    ALL_VALUES_LABEL,
    BaseComponentDTO,
    FilterWidget,
)
from app.domain.streamlit_components.contexts import ExportContext, PreviewContext
from app.domain.streamlit_components.filters.base_filter import BaseFilterComponent


class SelectboxFilterDTO(BaseComponentDTO):
    """Pydantic DTO for categorical dashboard filters.

    Fields:
        type: Discriminator fixed to ``"selectbox"``.
        field: Dataset column providing the filter options.
        scope: Filter scope (``"global"``).
        widget: UI variant (``selectbox``, ``radio``, ``segmented``, ``pills``, ``multiselect``).
    """

    type: Literal["selectbox"]
    field: str
    scope: Literal["global"] = "global"
    widget: FilterWidget = "selectbox"


class SelectboxFilterComponent(BaseFilterComponent[SelectboxFilterDTO]):
    """Categorical filter supporting selectbox, radio, segmented, pills, and multiselect.

    Fields:
        component_type: ``"selectbox"``.
        dto_model: ``SelectboxFilterDTO``.
    """

    component_type: ClassVar[str] = "selectbox"
    dto_model: ClassVar[type[BaseComponentDTO]] = SelectboxFilterDTO

    def custom_css(self, key_class: str) -> list[str]:
        """Apply horizontal alignment to filter labels and option groups.

        Args:
            key_class: Container CSS class name.

        Returns:
            List of CSS rule lines scoped to this filter widget.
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
            f'.{key_class} [data-testid="stButtonGroup"] > div,',
            f'.{key_class} [data-testid="stRadio"] > div[role="radiogroup"] {{',
            f"  justify-content: {flex_align} !important;",
            "}",
        ]

    def automatic_height(self) -> int:
        """Estimate natural pixel height based on the chosen filter widget variant.

        Returns:
            Estimated pixel height including top and bottom padding.
        """
        padding = max(0, self.dto.padding) * 2
        if self.dto.widget in {"radio", "segmented", "pills"}:
            return 104 + padding
        if self.dto.widget == "multiselect":
            return 120 + padding
        return 56 + padding

    def filter_options(self, dataframe: Any) -> list[str]:
        """Return ``ALL_VALUES_LABEL`` followed by up to 500 distinct sorted column values.

        Args:
            dataframe: Unfiltered source pandas DataFrame.

        Returns:
            List of string option labels beginning with ``ALL_VALUES_LABEL``.
        """
        field = self.dto.field
        if field not in dataframe.columns:
            return [ALL_VALUES_LABEL]
        values = sorted(dataframe[field].dropna().astype(str).unique().tolist())
        return [ALL_VALUES_LABEL, *values[:500]]

    def selected_value(self, dataframe: Any) -> Any:
        """Read and validate the current filter selection from ``st.session_state``.

        Args:
            dataframe: Unfiltered source DataFrame used to validate allowed options.

        Returns:
            Selected string value (or list of strings for ``multiselect``).
        """
        options = self.filter_options(dataframe)
        state_val = st.session_state.get(self.state_key())
        if self.dto.widget == "multiselect":
            selected = state_val if isinstance(state_val, list) else []
            allowed = set(options[1:])
            return [v for v in selected if v in allowed]
        selected_single = str(state_val or ALL_VALUES_LABEL)
        return selected_single if selected_single in options else ALL_VALUES_LABEL

    def apply_filter(self, source_df: Any, filtered_df: Any) -> Any:
        """Apply the active categorical selection to ``filtered_df``.

        Args:
            source_df: Unfiltered source DataFrame for option validation.
            filtered_df: Incrementally filtered DataFrame.

        Returns:
            Filtered pandas DataFrame.
        """
        field = self.dto.field
        if field not in source_df.columns:
            return filtered_df
        selected = self.selected_value(source_df)
        if isinstance(selected, list) and selected:
            return filtered_df[filtered_df[field].astype(str).isin(selected)]
        if selected != ALL_VALUES_LABEL and not isinstance(selected, list):
            return filtered_df[filtered_df[field].astype(str) == selected]
        return filtered_df

    def render_preview(self, ctx: PreviewContext) -> None:
        """Render the configured categorical filter widget in live preview.

        Args:
            ctx: Runtime preview context providing ``source_df``.
        """
        dataframe = ctx.source_df
        field = self.dto.field
        if dataframe is None or field not in dataframe.columns:
            st.warning(f"Колонка «{field}» не найдена.")
            return

        options = self.filter_options(dataframe)
        key = self.state_key()
        title = self.dto.title.strip()
        label = title or field
        visibility: Any = "visible" if title else "collapsed"
        widget = self.dto.widget
        width: Any = self.dto.content_width

        if widget == "multiselect":
            if not isinstance(st.session_state.get(key), list):
                st.session_state[key] = []
            st.multiselect(
                label,
                options[1:],
                key=key,
                label_visibility=visibility,
                width=320 if width == "content" else width,
            )
            return

        if st.session_state.get(key) not in options:
            st.session_state[key] = ALL_VALUES_LABEL
        if widget == "radio":
            st.radio(
                label,
                options,
                key=key,
                label_visibility=visibility,
                horizontal=True,
                width=width,
            )
        elif widget == "segmented":
            st.segmented_control(
                label,
                options,
                key=key,
                label_visibility=visibility,
                required=True,
                width=width,
            )
        elif widget == "pills":
            st.pills(
                label,
                options,
                key=key,
                label_visibility=visibility,
                required=True,
                width=width,
            )
        else:
            st.selectbox(
                label,
                options,
                key=key,
                label_visibility=visibility,
                width=280 if width == "content" else width,
            )

    def generate_filter_code(
        self,
        ctx: ExportContext,
        source_var: str,
        filtered_var: str,
    ) -> list[str]:
        """Generate readable Python code applying this categorical filter.

        Args:
            ctx: Export context (unused for categorical filtering).
            source_var: Variable name holding the unfiltered DataFrame.
            filtered_var: Variable name holding the filtered DataFrame to update.

        Returns:
            List of unindented Python lines.
        """
        del ctx
        field = self.dto.field
        key = self.state_key()
        if self.dto.widget == "multiselect":
            return dedent(f"""\
                if {field!r} in {source_var}.columns:
                    _raw_selected = st.session_state.get({key!r})
                    if isinstance(_raw_selected, list) and _raw_selected:
                        _allowed = set(sorted({source_var}[{field!r}].dropna().astype(str).unique().tolist())[:500])
                        _selected = [v for v in _raw_selected if v in _allowed]
                        if _selected:
                            {filtered_var} = {filtered_var}[{filtered_var}[{field!r}].astype(str).isin(_selected)]""").splitlines()

        return dedent(f"""\
            if {field!r} in {source_var}.columns:
                _selected = st.session_state.get({key!r}, {ALL_VALUES_LABEL!r})
                if _selected and _selected != {ALL_VALUES_LABEL!r}:
                    _allowed = set(sorted({source_var}[{field!r}].dropna().astype(str).unique().tolist())[:500])
                    if str(_selected) in _allowed:
                        {filtered_var} = {filtered_var}[{filtered_var}[{field!r}].astype(str) == str(_selected)]""").splitlines()

    def generate_code(self, ctx: ExportContext) -> list[str]:
        """Generate readable Streamlit code for only the selected categorical widget variant.

        Args:
            ctx: Export context used to resolve the dataset variable name.

        Returns:
            Generated Python source lines.
        """
        field = self.dto.field
        source_var = ctx.source_var(self.dto.dataset_id)
        if not source_var:
            return [f"st.warning({f'Колонка «{field}» не найдена.'!r})"]

        key = self.state_key()
        title = self.dto.title.strip()
        label = title or field
        visibility = "visible" if title else "collapsed"
        widget = self.dto.widget
        width = self.dto.content_width

        if widget == "multiselect":
            w = 320 if width == "content" else width
            return dedent(f"""\
                if {field!r} not in {source_var}.columns:
                    st.warning({f"Колонка «{field}» не найдена."!r})
                else:
                    _values = sorted({source_var}[{field!r}].dropna().astype(str).unique().tolist())[:500]
                    if not isinstance(st.session_state.get({key!r}), list):
                        st.session_state[{key!r}] = []
                    st.multiselect({label!r}, _values, key={key!r}, label_visibility={visibility!r}, width={w!r})""").splitlines()

        widget_calls = {
            "radio": f"st.radio({label!r}, _options, key={key!r}, label_visibility={visibility!r}, horizontal=True, width={width!r})",
            "segmented": f"st.segmented_control({label!r}, _options, key={key!r}, label_visibility={visibility!r}, required=True, width={width!r})",
            "pills": f"st.pills({label!r}, _options, key={key!r}, label_visibility={visibility!r}, required=True, width={width!r})",
        }
        default_w = 280 if width == "content" else width
        call = widget_calls.get(
            widget,
            f"st.selectbox({label!r}, _options, key={key!r}, label_visibility={visibility!r}, width={default_w!r})",
        )
        return dedent(f"""\
            if {field!r} not in {source_var}.columns:
                st.warning({f"Колонка «{field}» не найдена."!r})
            else:
                _values = sorted({source_var}[{field!r}].dropna().astype(str).unique().tolist())[:500]
                _options = [{ALL_VALUES_LABEL!r}, *_values]
                if st.session_state.get({key!r}) not in _options:
                    st.session_state[{key!r}] = {ALL_VALUES_LABEL!r}
                {call}""").splitlines()
