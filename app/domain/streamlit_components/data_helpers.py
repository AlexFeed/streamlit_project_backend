import re
from textwrap import dedent
from typing import Any

import pandas as pd

SUPPORTED_AGGREGATIONS = {"none", "sum", "mean", "count", "min", "max"}
SUPPORTED_SORT_ORDERS = {"none", "asc", "desc"}
SUPPORTED_SORT_FIELDS = {"x", "y"}


def numeric_series(series: Any) -> Any:
    """Convert a Series to numbers, tolerating space thousand separators and comma decimals.

    Args:
        series: Input pandas Series (numeric or string-typed).

    Returns:
        Numeric pandas Series with non-parseable entries coerced to ``NaN``.
    """
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce")
    normalized = (
        series.astype("string")
        .str.strip()
        .str.replace(" ", "", regex=False)
        .str.replace("\u00a0", "", regex=False)
        .str.replace(",", ".", regex=False)
    )
    return pd.to_numeric(normalized, errors="coerce")


def prepare_chart_data(
    dataframe: Any,
    x: str | None,
    y: str | None,
    aggregation: str = "none",
    sort_order: str = "none",
    sort_by: str = "x",
) -> pd.DataFrame:
    """Clean, aggregate, and sort two DataFrame columns for chart plotting.

    Args:
        dataframe: Source pandas DataFrame.
        x, y: Column names for horizontal and vertical axes.
        aggregation: Aggregation mode (``none``, ``sum``, ``mean``, ``count``, ``min``, ``max``).
        sort_order: Sort direction (``none``, ``asc``, ``desc``).
        sort_by: Axis column to sort by (``x`` or ``y``).

    Returns:
        Prepared two-column DataFrame.
    """
    if not x or not y:
        raise ValueError("X and Y fields must be selected for the chart")
    missing_fields = [field for field in (x, y) if field not in dataframe.columns]
    if missing_fields:
        raise KeyError(", ".join(missing_fields))
    if aggregation not in SUPPORTED_AGGREGATIONS:
        raise ValueError(f"Unknown aggregation: {aggregation}")
    if sort_order not in SUPPORTED_SORT_ORDERS:
        raise ValueError(f"Unknown sort order: {sort_order}")
    if sort_by not in SUPPORTED_SORT_FIELDS:
        raise ValueError(f"Unknown sort field: {sort_by}")

    chart_df: Any = dataframe[[x, y]].dropna().copy()
    if chart_df.empty:
        return chart_df
    if aggregation != "count":
        # Keep preview and canvas rules identical for values such as
        # "1 600" and "20,5" that are valid numeric CSV cells.
        chart_df[y] = numeric_series(chart_df[y])
        chart_df = chart_df.dropna(subset=[y])
    if aggregation != "none":
        chart_df = chart_df.groupby(x, as_index=False, dropna=False, sort=False)[y].agg(
            aggregation
        )
    if sort_order != "none":
        chart_df = chart_df.sort_values(
            by=y if sort_by == "y" else x,
            ascending=sort_order == "asc",
            kind="stable",
        )
    return chart_df


def calculate_metric(
    dataframe: Any,
    field: str | None,
    aggregation: str = "sum",
) -> Any:
    """Compute a single aggregated scalar from a DataFrame column.

    Args:
        dataframe: Source pandas DataFrame.
        field: Target column name.
        aggregation: Aggregation mode (``sum``, ``mean``, ``count``, ``min``, ``max``).

    Returns:
        Scalar number (``int`` or ``float``), or ``0`` if no numeric values exist.
    """
    if not field or field not in dataframe.columns:
        raise KeyError(field)
    if aggregation == "count":
        return int(dataframe[field].count())
    if aggregation not in SUPPORTED_AGGREGATIONS - {"none"}:
        raise ValueError(f"Unknown aggregation: {aggregation}")
    values = numeric_series(dataframe[field]).dropna()
    if values.empty:
        return 0
    result = values.agg(aggregation)
    return result.item() if hasattr(result, "item") else result


def format_metric(value: Any) -> str:
    """Format a number with space thousand separators (two decimals for floats).

    Args:
        value: Numeric scalar (``int`` or ``float``).

    Returns:
        Human-readable formatted number string.
    """
    if isinstance(value, float):
        return f"{value:,.2f}".replace(",", " ")
    return f"{value:,}".replace(",", " ")


def downsample_frame(dataframe: Any, limit: int) -> pd.DataFrame:
    """Uniformly sample rows from a DataFrame when it exceeds ``limit``.

    Args:
        dataframe: Source pandas DataFrame.
        limit: Maximum number of rows to keep (always preserves first and last rows).

    Returns:
        Original DataFrame if within ``limit``, or a sampled slice.
    """
    if len(dataframe) <= limit:
        return dataframe
    if limit <= 1:
        return dataframe.iloc[:1]
    last = len(dataframe) - 1
    indexes = sorted({round(index * last / (limit - 1)) for index in range(limit)})
    return dataframe.iloc[indexes]


def infer_x_type(series: Any, field: str | None, chart_type: str | None) -> str:
    """Infer Vega-Lite X-axis type (``nominal``, ``quantitative``, or ``temporal``).

    Args:
        series: X-axis pandas Series.
        field: Source column name inspected for date/time naming hints.
        chart_type: Component type (bar charts always use ``"nominal"``).

    Returns:
        Vega-Lite encoding type string.
    """
    if chart_type == "bar_chart":
        return "nominal"
    if pd.api.types.is_numeric_dtype(series):
        return "quantitative"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "temporal"
    field_name = str(field or "").lower()
    date_hints = (
        "date",
        "time",
        "day",
        "month",
        "year",
        "дата",
        "время",
        "день",
        "месяц",
        "год",
    )
    return "temporal" if any(hint in field_name for hint in date_hints) else "nominal"


def axis_tick_values(values: list[Any], layout_width: int) -> list[Any]:
    """Pick an evenly spaced subset of nominal X-axis tick labels for the card width.

    Args:
        values: Ordered list of category values on the X-axis.
        layout_width: Card width in grid columns (1..12).

    Returns:
        Deduplicated subset of tick values fitting the card width.
    """
    unique_values = list(dict.fromkeys(values))
    tick_budget = max(3, min(12, int(layout_width or 6)))
    if len(unique_values) <= tick_budget:
        return unique_values
    last = len(unique_values) - 1
    indexes = [round(index * last / (tick_budget - 1)) for index in range(tick_budget)]
    return [unique_values[index] for index in indexes]


def safe_identifier(raw: str, prefix: str = "item") -> str:
    """Convert a label or filename into a valid ASCII snake_case Python identifier.

    Args:
        raw: Source label or filename.
        prefix: Fallback when the slug is empty, and prefix when it starts with a digit.

    Returns:
        Valid Python identifier.
    """
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", raw).strip("_").lower()
    if not slug:
        return prefix
    return f"{prefix}_{slug}" if slug[0].isdigit() else slug


def unique_identifier(raw: str, fallback: str, used: set[str]) -> str:
    """Allocate a collision-free ASCII identifier and record it in ``used``.

    Args:
        raw: Source label, title, or filename stem.
        fallback: Fallback identifier if ``raw`` yields an empty slug.
        used: Mutable set of identifiers already allocated in the current scope.

    Returns:
        Unique valid Python identifier (suffixed with ``_2``, ``_3``, ... on collision).
    """
    base = safe_identifier(raw, fallback)
    slug = base
    suffix = 2
    while slug in used:
        slug = f"{base}_{suffix}"
        suffix += 1
    used.add(slug)
    return slug


_TO_NUMERIC_HELPER = dedent("""\
    def to_numeric_series(series):
        if pd.api.types.is_numeric_dtype(series):
            return pd.to_numeric(series, errors='coerce')
        normalized = (
            series.astype('string')
            .str.strip()
            .str.replace(' ', '', regex=False)
            .str.replace('\\u00a0', '', regex=False)
            .str.replace(',', '.', regex=False)
        )
        return pd.to_numeric(normalized, errors='coerce')""")

_FORMAT_METRIC_HELPER = dedent("""\
    def format_metric(value):
        if isinstance(value, float):
            return f'{value:,.2f}'.replace(',', ' ')
        return f'{value:,}'.replace(',', ' ')""")


def _build_render_vega_chart_helper(
    used_chart_types: set[str],
    theme: str = "dark",
) -> str:
    """Build a compact ``render_vega_chart`` helper containing only used chart branches.

    Args:
        used_chart_types: Chart component types on the dashboard; defaults to line charts if empty.
        theme: Active dashboard theme (``"dark"`` or ``"light"``).

    Returns:
        Python source of the helper function.
    """
    active = used_chart_types or {"line_chart"}
    uses_line, uses_area = "line_chart" in active, "area_chart" in active
    uses_bar, uses_scatter = "bar_chart" in active, "scatter_plot" in active
    grid_color = "#e2e8f0" if theme == "light" else "#1f2937"
    grid_opacity = 0.9 if theme == "light" else 0.75
    axis_color = "#cbd5e1" if theme == "light" else "#334155"

    header = (
        dedent("""\
        def render_vega_chart(
            chart_df, *, x_col, y_col, x_title, y_title, chart_type, height,
            layout_width=6, point_limit=400, color='#3b82f6', color_mode='solid',
            palette=None, axis_label_color='#94a3b8', axis_label_size=11,
            axis_title_color='#94a3b8', axis_title_size=12,
        ):
            if chart_df.empty:
                st.info('Нет данных для отображения.')
                return
            if len(chart_df) > point_limit:
                if point_limit <= 1:
                    chart_df = chart_df.iloc[:1]
                else:
                    last = len(chart_df) - 1
                    idx = sorted({round(i * last / (point_limit - 1)) for i in range(point_limit)})
                    chart_df = chart_df.iloc[idx]
            chart_df = chart_df.copy()
            x_series = chart_df[x_col]
            if chart_type == 'bar_chart':
                x_type = 'nominal'
            elif pd.api.types.is_numeric_dtype(x_series):
                x_type = 'quantitative'
            elif pd.api.types.is_datetime64_any_dtype(x_series):
                x_type = 'temporal'
            else:
                hints = ('date', 'time', 'day', 'month', 'year', 'дата', 'время', 'день', 'месяц', 'год')
                x_type = 'temporal' if any(h in str(x_title).lower() for h in hints) else 'nominal'
            if x_type == 'temporal':
                chart_df[x_col] = pd.to_datetime(chart_df[x_col], errors='coerce')
                chart_df = chart_df.dropna(subset=[x_col])
                if chart_df.empty:
                    st.info('Нет данных для отображения.')
                    return
            plot_df = pd.DataFrame({'x': chart_df[x_col], 'y': chart_df[y_col].astype(float)})
            plot_df['label'] = plot_df['x'].astype(str)
            if x_type == 'nominal' and chart_type != 'scatter_plot':
                counts, labels = {}, []
                for value in plot_df['label']:
                    seen = counts.get(value, 0) + 1
                    counts[value] = seen
                    labels.append(value if seen == 1 else f'{value} · {seen}')
                plot_df['x'] = labels
            x_axis = {
                'labelColor': axis_label_color, 'labelFontSize': axis_label_size,
                'titleColor': axis_title_color, 'titleFontSize': axis_title_size,
                'grid': False, 'labelOverlap': 'greedy', 'labelLimit': 110,
                'labelAngle': -35 if x_type == 'nominal' and len(plot_df) > 6 else 0,
            }
            if x_type == 'nominal':
                uniq = list(dict.fromkeys(plot_df['x'].tolist()))
                budget = max(3, min(12, int(layout_width or 6)))
                if len(uniq) > budget:
                    last = len(uniq) - 1
                    uniq = [uniq[round(i * last / (budget - 1))] for i in range(budget)]
                x_axis['values'] = uniq
            elif x_type == 'temporal':
                x_axis.update({'format': '%d.%m.%Y', 'tickCount': max(3, min(10, int(layout_width or 6)))})
            tooltip = [
                {'field': 'label', 'type': 'nominal', 'title': x_title},
                {'field': 'y', 'type': 'quantitative', 'title': y_title, 'format': ',.2f'},
            ]
            palette = palette or ['#0ea5e9', '#8b5cf6']
            if color_mode == 'gradient' and chart_type in {'bar_chart', 'scatter_plot'}:
                color_enc = {'field': 'y', 'type': 'quantitative', 'scale': {'range': palette}, 'legend': None}
            elif color_mode == 'categorical' and chart_type in {'bar_chart', 'scatter_plot'}:
                color_enc = {'field': 'label', 'type': 'nominal', 'scale': {'range': palette}, 'legend': None}
            else:
                color_enc = {'value': color}
            encoding = {
                'x': {'field': 'x', 'type': x_type, 'title': x_title, 'sort': None, 'axis': x_axis},
                'y': {
                    'field': 'y', 'type': 'quantitative', 'title': y_title,
                    'axis': {
                        'labelColor': axis_label_color, 'labelFontSize': axis_label_size,
                        'titleColor': axis_title_color, 'titleFontSize': axis_title_size,
                        'gridColor': '#1f2937', 'gridOpacity': 0.75,
                    },
                },
                'color': color_enc,
            }""")
        .replace(
            "'gridColor': '#1f2937', 'gridOpacity': 0.75",
            f"'gridColor': {grid_color!r}, 'gridOpacity': {grid_opacity}",
        )
        .splitlines()
    )

    mark_map = [
        (
            "bar_chart",
            "mark = {'type': 'bar', 'cornerRadiusTopLeft': 5, 'cornerRadiusTopRight': 5}",
        ),
        ("area_chart", "mark = {'type': 'area', 'line': True, 'opacity': 0.3}"),
        ("scatter_plot", "mark = {'type': 'point', 'filled': True}"),
        (
            "line_chart",
            "mark = {'type': 'line', 'point': len(plot_df) <= 80, 'strokeWidth': 2.5}",
        ),
    ]
    used_marks = [(k, stmt) for k, stmt in mark_map if k in active]
    if len(used_marks) == 1:
        header.append(f"    {used_marks[0][1]}")
    else:
        for i, (key, stmt) in enumerate(used_marks):
            branch = (
                "if"
                if i == 0
                else (
                    "else:"
                    if i == len(used_marks) - 1
                    else f"elif chart_type == {key!r}:"
                )
            )
            header.append(f"    {branch if i > 0 else f'if chart_type == {key!r}:'}")
            header.append(f"        {stmt}")

    spec_lines = dedent(f"""\
        spec = {{
            'height': max(120, height),
            'autosize': {{'type': 'fit', 'contains': 'padding', 'resize': True}},
            'padding': {{'top': 4, 'right': 4, 'bottom': 4, 'left': 4}},
            'config': {{
                'background': 'transparent',
                'view': {{'stroke': None}},
                'axis': {{'domainColor': {axis_color!r}, 'tickColor': {axis_color!r}}},
            }},
        }}""").splitlines()
    header.extend(f"    {line}" for line in spec_lines)

    spec_variants: list[tuple[str, list[str]]] = []
    if uses_line or uses_area:
        cond = (
            "chart_type in {'line_chart', 'area_chart'}"
            if (uses_line and uses_area)
            else f"chart_type == {('line_chart' if uses_line else 'area_chart')!r}"
        )
        spec_variants.append(
            (
                cond,
                [
                    "hover = {'name': 'hover', 'select': {'type': 'point', 'encodings': ['x'], 'nearest': True, 'on': 'pointerover', 'clear': 'pointerout'}}",
                    "spec['layer'] = [",
                    "    {'mark': mark, 'encoding': encoding},",
                    "    {'params': [hover], 'mark': {'type': 'rule', 'color': '#64748b', 'strokeWidth': 1}, 'encoding': {'x': encoding['x'], 'opacity': {'condition': {'param': 'hover', 'empty': False, 'value': 0.75}, 'value': 0}, 'tooltip': tooltip}},",
                    "    {'transform': [{'filter': {'param': 'hover', 'empty': False}}], 'mark': {'type': 'point', 'filled': True, 'size': 125, 'stroke': '#f8fafc', 'strokeWidth': 1.5}, 'encoding': {'x': encoding['x'], 'y': encoding['y'], 'color': encoding['color']}},",
                    "]",
                ],
            )
        )
    if uses_scatter:
        spec_variants.append(
            (
                "chart_type == 'scatter_plot'",
                [
                    "hover = {'name': 'hover', 'select': {'type': 'point', 'nearest': True, 'on': 'pointerover', 'clear': 'pointerout'}}",
                    "spec['layer'] = [",
                    "    {'mark': mark, 'encoding': {**encoding, 'size': {'condition': {'param': 'hover', 'empty': False, 'value': 150}, 'value': 64}, 'opacity': {'condition': {'param': 'hover', 'empty': False, 'value': 1}, 'value': 0.72}}},",
                    "    {'params': [hover], 'mark': {'type': 'point', 'filled': True, 'size': 420, 'opacity': 0.001}, 'encoding': {'x': encoding['x'], 'y': encoding['y'], 'tooltip': tooltip}},",
                    "]",
                ],
            )
        )
    if uses_bar:
        spec_variants.append(
            (
                "chart_type == 'bar_chart'",
                [
                    "spec.update({'mark': mark, 'encoding': {**encoding, 'tooltip': tooltip}})"
                ],
            )
        )

    if len(spec_variants) == 1:
        header.extend(f"    {stmt}" for stmt in spec_variants[0][1])
    else:
        for i, (cond, stmts) in enumerate(spec_variants):
            branch = (
                f"if {cond}:"
                if i == 0
                else ("else:" if i == len(spec_variants) - 1 else f"elif {cond}:")
            )
            header.append(f"    {branch}")
            header.extend(f"        {stmt}" for stmt in stmts)

    header.append("    st.vega_lite_chart(plot_df, spec, width='stretch', theme=None)")
    return "\n".join(header)


def build_export_helpers_code(
    used_helpers: set[str],
    used_chart_types: set[str] | None = None,
    theme: str = "dark",
) -> list[str]:
    """Assemble only the helper functions actually used by an exported dashboard.

    Args:
        used_helpers: Helper names requested during export code generation.
        used_chart_types: Chart component types present on the dashboard.
        theme: Active dashboard theme (``"dark"`` or ``"light"``).

    Returns:
        Python lines for the ``# Helpers`` section, or an empty list if none are needed.
    """
    blocks: list[str] = []
    if "to_numeric_series" in used_helpers:
        blocks.append(_TO_NUMERIC_HELPER)
    if "format_metric" in used_helpers:
        blocks.append(_FORMAT_METRIC_HELPER)
    if "render_vega_chart" in used_helpers:
        blocks.append(
            _build_render_vega_chart_helper(used_chart_types or set(), theme=theme)
        )

    if not blocks:
        return []
    return ["# --- Helpers ---", "", *"\n\n\n".join(blocks).splitlines(), ""]
