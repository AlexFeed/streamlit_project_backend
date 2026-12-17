import math
from typing import Any, TypeGuard

import streamlit as st

from app.domain.streamlit_components.base_component import (
    BaseCompactComponent,
    BaseComponent,
)
from app.domain.streamlit_components.base_dto import (
    CARD_CHROME_HEIGHT,
    DEFAULT_PAGE_ID,
    GRID_COLUMN_GAP,
    GRID_COLUMNS,
    GRID_ROW_GAP,
    GRID_ROW_HEIGHT,
    STREAMLIT_CHROME_HEIGHT,
)
from app.domain.streamlit_components.containers.base_container import (
    BaseContainerComponent,
)
from app.domain.streamlit_components.contexts import ExportContext, PreviewContext
from app.domain.streamlit_components.filters.base_filter import BaseFilterComponent
from app.domain.streamlit_components.registry import (
    ComponentRegistry,
    component_registry,
)


NATIVE_PAGE_CSS = """\
.stApp {
  background:
    radial-gradient(circle at 80% -10%, rgba(37, 99, 235, .14), transparent 32rem),
    radial-gradient(circle at 8% 6%, rgba(14, 165, 233, .08), transparent 25rem),
    #09090b;
  color: #f8fafc;
}
[data-testid="stHeader"],
header[data-testid="stHeader"] {
  display: none !important;
}
.block-container {
  width: 100%;
  max-width: 100%;
  padding: 1.5rem 1rem 2rem;
}
.block-container h1 {
  margin: 0;
  color: #f8fafc;
  font-size: clamp(1.7rem, 2.7vw, 2.45rem);
  font-weight: 760;
  letter-spacing: -.045em;
  line-height: 1.25;
}
[data-testid="stCaptionContainer"] {
  margin: .4rem 0 1.5rem;
  color: #94a3b8;
  font-size: 0.92rem;
}
[data-testid="stVerticalBlockBorderWrapper"] {
  border-color: rgba(148, 163, 184, .15);
  border-radius: 16px;
  background:
    radial-gradient(circle at 100% 0, rgba(59,130,246,.08), transparent 34%),
    linear-gradient(145deg, rgba(19, 22, 29, .98), rgba(12, 14, 19, .98));
  box-shadow: 0 14px 36px rgba(0, 0, 0, .18);
}
[data-testid="stMetric"] {
  padding: .25rem .15rem;
}
[data-testid="stMetricLabel"] {
  color: #94a3b8;
}
[data-testid="stMetricValue"] {
  color: #f8fafc;
  font-size: clamp(1.35rem, 2vw, 2rem);
  font-weight: 760;
  letter-spacing: -.04em;
  overflow: visible !important;
  text-overflow: clip !important;
  white-space: nowrap !important;
}
[data-testid="stMetricValue"] > div {
  overflow: visible !important;
  text-overflow: clip !important;
  white-space: nowrap !important;
}
[data-testid="stElementToolbar"] {
  top: .35rem !important;
  right: .35rem !important;
  z-index: 1000 !important;
  overflow: visible !important;
  border: 1px solid rgba(148, 163, 184, .22) !important;
  border-radius: 9px !important;
  background: #111318 !important;
  box-shadow: 0 8px 24px rgba(0, 0, 0, .3) !important;
}
[data-testid="stElementToolbar"] button {
  color: #cbd5e1 !important;
  background: transparent !important;
}
[data-testid="stElementToolbar"] button:hover {
  color: #f8fafc !important;
  background: rgba(148, 163, 184, .12) !important;
}
[data-testid="stSelectbox"] label {
  color: #cbd5e1;
  font-size: .86rem;
  font-weight: 650;
}
[data-baseweb="select"] > div {
  min-height: 44px;
  border-color: rgba(148, 163, 184, .22);
  border-radius: 11px;
  background: #0b0e14;
}
[data-testid="stButtonGroup"] button[aria-pressed="true"],
[data-testid="stButtonGroup"] button[data-selected="true"],
[data-testid="stBaseButton-pillsActive"],
[data-testid="stBaseButton-segmented_controlActive"] {
  background-color: #f47721 !important;
  border-color: #f47721 !important;
  color: #ffffff !important;
}
[data-testid="stButtonGroup"] button[aria-pressed="true"] *,
[data-testid="stButtonGroup"] button[data-selected="true"] *,
[data-testid="stBaseButton-pillsActive"] *,
[data-testid="stBaseButton-segmented_controlActive"] * {
  color: #ffffff !important;
  -webkit-text-fill-color: #ffffff !important;
}
footer {
  display: none !important;
  visibility: hidden;
}
@media (max-width: 760px) {
  .block-container {
    padding-right: 1rem;
    padding-left: 1rem;
  }
}"""

NATIVE_PAGE_STYLE = f"\n<style>\n{NATIVE_PAGE_CSS}\n</style>\n"

NATIVE_LIGHT_PAGE_CSS = """\
.stApp {
  background:
    radial-gradient(circle at 80% -10%, rgba(59, 130, 246, .06), transparent 32rem),
    radial-gradient(circle at 8% 6%, rgba(14, 165, 233, .05), transparent 25rem),
    #f8fafc;
  color: #342f2b;
}
[data-testid="stHeader"],
header[data-testid="stHeader"] {
  display: none !important;
}
.block-container {
  width: 100%;
  max-width: 100%;
  padding: 1.5rem 1rem 2rem;
}
.block-container h1 {
  margin: 0;
  color: #0f172a;
  font-size: clamp(1.7rem, 2.7vw, 2.45rem);
  font-weight: 760;
  letter-spacing: -.045em;
  line-height: 1.25;
}
[data-testid="stCaptionContainer"] {
  margin: .4rem 0 1.5rem;
  color: #64748b;
  font-size: 0.92rem;
}
[data-testid="stVerticalBlockBorderWrapper"] {
  border-color: rgba(15, 23, 42, .12);
  border-radius: 16px;
  background: #ffffff;
  box-shadow: 0 4px 16px rgba(15, 23, 42, .05);
}
[data-testid="stMetric"] {
  padding: .25rem .15rem;
}
[data-testid="stMetricLabel"] {
  color: #64748b;
}
[data-testid="stMetricValue"] {
  color: #0f172a;
  font-size: clamp(1.35rem, 2vw, 2rem);
  font-weight: 760;
  letter-spacing: -.04em;
  overflow: visible !important;
  text-overflow: clip !important;
  white-space: nowrap !important;
}
[data-testid="stMetricValue"] > div {
  overflow: visible !important;
  text-overflow: clip !important;
  white-space: nowrap !important;
}
[data-testid="stElementToolbar"] {
  top: .35rem !important;
  right: .35rem !important;
  z-index: 1000 !important;
  overflow: visible !important;
  border: 1px solid rgba(15, 23, 42, .12) !important;
  border-radius: 9px !important;
  background: #ffffff !important;
  box-shadow: 0 8px 20px rgba(15, 23, 42, .10) !important;
}
[data-testid="stElementToolbar"] button {
  color: #475569 !important;
  background: transparent !important;
}
[data-testid="stElementToolbar"] button:hover {
  color: #0f172a !important;
  background: rgba(15, 23, 42, .06) !important;
}
[data-testid="stSelectbox"] label {
  color: #334155;
  font-size: .86rem;
  font-weight: 650;
}
[data-baseweb="select"] > div {
  min-height: 44px;
  border-color: rgba(15, 23, 42, .16);
  border-radius: 11px;
  background: #ffffff;
  color: #0f172a;
}
[data-baseweb="input"],
[data-baseweb="input"] > div,
[data-baseweb="input"] input,
[data-testid="stDateInput"] > div > div {
  background-color: #ffffff !important;
  border-color: rgba(15, 23, 42, .16) !important;
  color: #0f172a !important;
  -webkit-text-fill-color: #0f172a !important;
  opacity: 1 !important;
}
[data-testid="stButtonGroup"] button:not([aria-pressed="true"]):not([data-selected="true"]):not([data-testid$="Active"]),
[data-testid="stBaseButton-pills"]:not([aria-pressed="true"]):not([data-selected="true"]),
[data-testid="stBaseButton-segmented_control"]:not([aria-pressed="true"]):not([data-selected="true"]) {
  background-color: #ffffff !important;
  border-color: rgba(15, 23, 42, .16) !important;
}
[data-testid="stButtonGroup"] button[aria-pressed="true"],
[data-testid="stButtonGroup"] button[data-selected="true"],
[data-testid="stBaseButton-pillsActive"],
[data-testid="stBaseButton-segmented_controlActive"] {
  background-color: #f47721 !important;
  border-color: #f47721 !important;
  color: #ffffff !important;
}
[data-testid="stButtonGroup"] button[aria-pressed="true"] *,
[data-testid="stButtonGroup"] button[data-selected="true"] *,
[data-testid="stBaseButton-pillsActive"] *,
[data-testid="stBaseButton-segmented_controlActive"] * {
  color: #ffffff !important;
  -webkit-text-fill-color: #ffffff !important;
}
footer {
  display: none !important;
  visibility: hidden;
}
@media (max-width: 760px) {
  .block-container {
    padding-right: 1rem;
    padding-left: 1rem;
  }
}"""


def native_page_css(theme: str = "dark") -> str:
    """Return global Streamlit page CSS matching the requested ``theme``."""
    return NATIVE_LIGHT_PAGE_CSS if theme == "light" else NATIVE_PAGE_CSS


def native_page_style(theme: str = "dark") -> str:
    """Wrap global Streamlit page CSS in ``<style>`` tags for ``theme``."""
    return f"\n<style>\n{native_page_css(theme)}\n</style>\n"


def resolve_content_height(
    component: BaseComponent[Any],
    container_height: int | None,
) -> int:
    """Compute inner content height in pixels after reserving card chrome.

    Args:
        component: Instantiated dashboard component.
        container_height: Outer grid cell height in pixels, or ``None`` for auto/grouped.

    Returns:
        Available inner height in pixels for the component body.
    """
    requested = component.dto.layout.height
    if isinstance(component, BaseCompactComponent):
        return max(60, requested)
    outer = container_height or (requested + CARD_CHROME_HEIGHT)
    title_height = STREAMLIT_CHROME_HEIGHT if component.dto.title else 44
    return max(140, outer - title_height)


def _card_container_height(
    component: BaseComponent[Any],
    *,
    container_height: int | None,
    content_height: int,
    grouped: bool,
) -> Any:
    """Resolve the ``height`` argument passed to ``st.container(...)`` for a card.

    Args:
        component: Instantiated dashboard component.
        container_height: Outer grid cell height in pixels, or ``None``.
        content_height: Computed inner content height in pixels.
        grouped: ``True`` when rendered inside a layout group or tab group.

    Returns:
        ``"content"`` for auto-sized compact widgets, or an integer height in pixels.
    """
    is_compact = isinstance(component, BaseCompactComponent)
    height_mode = component.dto.height_mode or ("auto" if is_compact else "fixed")
    is_content_sized = is_compact and (grouped or height_mode == "auto")
    if is_content_sized:
        return "content"
    return container_height or content_height


def render_component_card(component: BaseComponent[Any], ctx: PreviewContext) -> None:
    """Render a component wrapped in its styled ``st.container`` card during preview.

    Args:
        component: Instantiated dashboard component.
        ctx: Runtime preview context populated for this component.
    """
    if ctx.render_card is None:
        ctx.render_card = render_component_card
    ctx.content_height = resolve_content_height(component, ctx.container_height)
    if isinstance(component, BaseContainerComponent):
        component.render_preview(ctx)
        return

    box_height = _card_container_height(
        component,
        container_height=ctx.container_height,
        content_height=ctx.content_height,
        grouped=ctx.grouped,
    )
    with st.container(
        height=box_height,
        border=component.show_border(),
        key=component.container_key(),
        horizontal_alignment=component.dto.content_alignment,
        vertical_alignment=component.dto.vertical_alignment,
    ):
        component.render_preview(ctx)


def generate_component_card(
    component: BaseComponent[Any], ctx: ExportContext
) -> list[str]:
    """Generate exported Python code wrapping a component in its ``st.container`` card.

    Args:
        component: Instantiated dashboard component.
        ctx: Export context with DataFrame variable names and helper tracking.

    Returns:
        List of unindented Python statement lines for the component card.
    """
    if ctx.generate_card is None:
        ctx.generate_card = generate_component_card
    ctx.content_height = resolve_content_height(component, ctx.container_height)
    if isinstance(component, BaseContainerComponent):
        return component.generate_code(ctx)

    box_height = _card_container_height(
        component,
        container_height=ctx.container_height,
        content_height=ctx.content_height,
        grouped=ctx.grouped,
    )
    h_align = component.dto.content_alignment
    v_align = component.dto.vertical_alignment
    title = component.dto.title.strip()
    header = (
        f"# {component.component_type}: {title}"
        if title
        else f"# {component.component_type} ({component.dto.id})"
    )
    body = component.generate_code(ctx)
    lines = [
        header,
        (
            f"with st.container(height={box_height!r}, border={component.show_border()!r}, "
            f"key={component.container_key()!r}, "
            f"horizontal_alignment={h_align!r}, vertical_alignment={v_align!r}):"
        ),
    ]
    if not body:
        lines.append("    pass")
    else:
        for line in body:
            lines.append(f"    {line}" if line else "")
    return lines


def pages_from_schema(schema: dict[str, Any]) -> list[dict[str, Any]]:
    """Return ordered page definitions from a dashboard schema.

    Args:
        schema: Validated dashboard schema dictionary.

    Returns:
        Page dicts sorted by ``order`` (falls back to a single default page).
    """
    pages = schema.get("pages") or [
        {"id": DEFAULT_PAGE_ID, "title": "Главная", "order": 1}
    ]
    return sorted(pages, key=lambda page: page.get("order", 0))


def needs_navigation(
    schema: dict[str, Any],
    *,
    registry: ComponentRegistry | None = None,
) -> bool:
    """Return ``True`` when the dashboard requires ``st.navigation`` routing.

    Args:
        schema: Validated dashboard schema dictionary.
        registry: Optional custom ``ComponentRegistry`` inspected for ``requires_navigation``.

    Returns:
        ``True`` if the schema defines multiple pages or any navigation component.
    """
    if len(pages_from_schema(schema)) > 1:
        return True
    active_registry = registry or component_registry
    # Navigation components (e.g. PageLinkComponent) opt in via a `requires_navigation` class flag.
    return any(
        active_registry.has(view.get("type"))
        and bool(
            getattr(
                active_registry.resolve(view.get("type")),
                "requires_navigation",
                False,
            )
        )
        for view in schema.get("views", [])
    )


def components_from_schema(
    schema: dict[str, Any],
    page_id: str | None = None,
    parent_id: str | None = None,
    *,
    include_nested: bool = False,
) -> list[dict[str, Any]]:
    """Return ordered components on ``page_id``, optionally including nested children.

    Args:
        schema: Validated dashboard schema dictionary.
        page_id: Page ID to filter by, or ``None`` for all pages.
        parent_id: Parent container ID (``None`` selects root-level components);
            ignored when ``include_nested=True``.
        include_nested: When ``True``, return both root and container-nested components.

    Returns:
        Matching component config dicts sorted by ``order``.
    """
    components = [*schema.get("filters", []), *schema.get("views", [])]
    if page_id is not None:
        components = [
            c for c in components if c.get("pageId", DEFAULT_PAGE_ID) == page_id
        ]
    if not include_nested:
        components = [c for c in components if c.get("parentId") == parent_id]
    return sorted(components, key=lambda item: item.get("order", 0))


def resolve_dataset_id(
    component: dict[str, Any], datasets: dict[str, Any]
) -> str | None:
    """Resolve the component's ``datasetId`` or fall back to the primary dataset.

    Args:
        component: Component config dictionary.
        datasets: Mapping of available ``datasetId -> DataFrame``.

    Returns:
        Matched dataset ID string, or ``None`` when ``datasets`` is empty.
    """
    ds_id = component.get("datasetId")
    if ds_id and ds_id in datasets:
        return str(ds_id)
    first = next(iter(datasets), None)
    return str(first) if first is not None else None


def grid_pixel_height(grid_rows: int) -> int:
    """Convert a grid row span into pixel height including inter-row gaps.

    Args:
        grid_rows: Number of 20 px CSS grid tracks spanned by the card.

    Returns:
        Total height in pixels.
    """
    return (
        max(1, int(grid_rows)) * GRID_ROW_HEIGHT
        + max(0, int(grid_rows) - 1) * GRID_ROW_GAP
    )


def component_grid_height(component: BaseComponent[Any]) -> int:
    """Compute the number of CSS grid rows occupied by a component.

    Args:
        component: Instantiated dashboard component.

    Returns:
        Positive integer row span on the 12-column CSS grid.
    """
    requested = component.dto.layout.height
    pitch = GRID_ROW_HEIGHT + GRID_ROW_GAP
    if isinstance(component, BaseCompactComponent):
        mode = component.dto.height_mode or component.default_height_mode
        if mode == "auto":
            return max(
                1, math.ceil((component.automatic_height() + GRID_ROW_GAP) / pitch)
            )
        return max(1, (requested + GRID_ROW_GAP + pitch - 1) // pitch)

    chrome = CARD_CHROME_HEIGHT if component.has_card_chrome else 0
    return max(1, (requested + chrome + GRID_ROW_GAP + pitch - 1) // pitch)


def _auto_container_height(component: BaseCompactComponent[Any]) -> int:
    """Return minimum pixel height for an auto-sized card including optional border.

    Args:
        component: Compact component instance to measure.

    Returns:
        Minimum height in pixels.
    """
    return component.automatic_height() + (2 if component.show_border() else 0)


def _uses_auto_css_height(
    component: BaseComponent[Any],
) -> TypeGuard[BaseCompactComponent[Any]]:
    """Return ``True`` when CSS grid rules should size the card to its content height.

    Args:
        component: Component instance to inspect.

    Returns:
        ``True`` if compact auto-height CSS should be applied.
    """
    return (
        isinstance(component, BaseCompactComponent)
        and component.dto.height_mode == "auto"
    )


def pack_components(
    components: list[dict[str, Any]],
    *,
    registry: ComponentRegistry | None = None,
) -> list[dict[str, Any]]:
    """Pack root components onto the 12-column grid without overlaps.

    Args:
        components: Root-level component config dicts.
        registry: Component registry used to resolve width bounds and row heights.

    Returns:
        Placement dicts ``{"x", "y", "w", "h", "component"}`` sorted by ``order``.
    """
    active_registry = registry or component_registry
    placed: list[dict[str, Any]] = []

    def overlaps(a: dict[str, Any], b: dict[str, Any]) -> bool:
        """Return ``True`` if two grid placement rectangles intersect."""
        return (
            a["x"] < b["x"] + b["w"]
            and a["x"] + a["w"] > b["x"]
            and a["y"] < b["y"] + b["h"]
            and a["y"] + a["h"] > b["y"]
        )

    ordered = sorted(components, key=lambda item: item.get("order", 0))
    explicit = [
        c
        for c in ordered
        if isinstance(c.get("layout", {}).get("x"), int)
        and isinstance(c.get("layout", {}).get("y"), int)
    ]
    automatic = [c for c in ordered if c not in explicit]

    for raw in explicit:
        comp = active_registry.create(raw)
        layout = comp.dto.layout
        width = max(comp.min_width, min(GRID_COLUMNS, layout.width))
        candidate: dict[str, Any] = {
            "x": max(0, min(GRID_COLUMNS - width, layout.x or 0)),
            "y": max(0, layout.y or 0),
            "w": width,
            "h": component_grid_height(comp),
            "component": raw,
        }
        while collisions := [item for item in placed if overlaps(candidate, item)]:
            candidate["y"] = max(item["y"] + item["h"] for item in collisions)
        placed.append(candidate)

    for raw in automatic:
        comp = active_registry.create(raw)
        width = max(
            comp.min_width,
            min(GRID_COLUMNS, comp.dto.layout.width),
        )
        height = component_grid_height(comp)
        position: dict[str, Any] | None = None
        for y in range(10000):
            for x in range(GRID_COLUMNS - width + 1):
                candidate = {"x": x, "y": y, "w": width, "h": height}
                if not any(overlaps(candidate, item) for item in placed):
                    position = candidate
                    break
            if position:
                break
        placed.append(
            {
                **(position or {"x": 0, "y": 0, "w": width, "h": height}),
                "component": raw,
            }
        )

    return sorted(placed, key=lambda item: item["component"].get("order", 0))


def dashboard_grid_css(
    placements: list[dict[str, Any]],
    components: list[dict[str, Any]] | None = None,
    *,
    grid_key: str = "dashboard_grid",
    registry: ComponentRegistry | None = None,
    theme: str = "dark",
) -> str:
    """Generate CSS rules (without ``<style>`` tags) for a dashboard grid and cards.

    Args:
        placements: Root grid placements produced by ``pack_components``.
        components: Full list of page components (root + nested) for card styling;
            defaults to components extracted from ``placements``.
        grid_key: Streamlit container key scoping the CSS Grid selector.
        registry: Optional custom ``ComponentRegistry``.

    Returns:
        Raw CSS string ready for ``styles.css`` or wrapping in ``<style>``.
    """
    active_registry = registry or component_registry
    max_row = max((item["y"] + item["h"] for item in placements), default=1)
    grid = f".st-key-{grid_key}"
    rules = [
        f"{grid} {{",
        "  display: grid !important;",
        f"  grid-template-columns: repeat({GRID_COLUMNS}, minmax(0, 1fr));",
        f"  grid-template-rows: repeat({max_row}, {GRID_ROW_HEIGHT}px);",
        f"  column-gap: {GRID_COLUMN_GAP}px !important;",
        f"  row-gap: {GRID_ROW_GAP}px !important;",
        f"  gap: {GRID_ROW_GAP}px {GRID_COLUMN_GAP}px !important;",
        "  align-items: stretch;",
        "}",
        # Streamlit wraps every keyed container in a layout wrapper. Its
        # default block spacing used to be added on top of our grid gap,
        # making vertical neighbours farther apart than horizontal ones.
        f'{grid} > [data-testid="stLayoutWrapper"] {{',
        "  margin: 0 !important;",
        "  padding-block: 0 !important;",
        "}",
    ]

    # Instantiate and DTO-validate each raw component dict once across both CSS passes.
    component_cache: dict[int, BaseComponent[Any]] = {}

    def get_component(raw_component: dict[str, Any]) -> BaseComponent[Any]:
        key = id(raw_component)
        if key not in component_cache:
            component_cache[key] = active_registry.create(raw_component)
        return component_cache[key]

    for item in placements:
        raw = item["component"]
        comp = get_component(raw)
        key_class = f"st-key-{comp.container_key()}"
        auto_height = _uses_auto_css_height(comp)
        item_rules = [
            f'{grid} > [data-testid="stLayoutWrapper"]:has(.{key_class}) {{',
            f"  grid-column: {item['x'] + 1} / span {item['w']};",
            f"  grid-row: {item['y'] + 1} / span {item['h']};",
            "  min-width: 0;",
            "  box-sizing: border-box;",
            f"  padding: {comp.dto.spacing}px;",
            "  height: auto;" if auto_height else "  height: 100%;",
        ]
        if auto_height:
            item_rules.extend(
                [
                    f"  min-height: {_auto_container_height(comp)}px;",
                    "  align-self: start;",
                    "  overflow: visible;",
                ]
            )
        item_rules.append("}")
        rules.extend(item_rules)

    styled = sorted(
        components or [item["component"] for item in placements],
        key=lambda c: (c.get("parentId") is not None, c.get("order", 0)),
    )
    for raw in styled:
        comp = get_component(raw)
        key_class = f"st-key-{comp.container_key()}"
        if comp.show_background():
            bg = (
                "rgba(255, 255, 255, 0.96)"
                if theme == "light"
                else "rgba(24, 24, 27, 0.58)"
            )
            rules.extend(
                [
                    f".{key_class} {{",
                    f"  background: {bg};",
                    "  border-radius: 0.75rem;",
                    "}",
                ]
            )
        if _uses_auto_css_height(comp):
            min_h = _auto_container_height(comp)
            rules.extend(
                [
                    f".{key_class} {{",
                    "  height: auto !important;",
                    f"  min-height: {min_h}px !important;",
                    "  overflow: visible !important;",
                    "  justify-content: flex-start !important;",
                    "}",
                    f'.{key_class} > [data-testid="stVerticalBlock"] {{',
                    "  gap: 0 !important;",
                    "}",
                    (
                        f'.{key_class}[data-testid="stVerticalBlockBorderWrapper"], '
                        f'.{key_class} [data-testid="stVerticalBlockBorderWrapper"] {{'
                    ),
                    "  height: auto !important;",
                    "  min-height: 0 !important;",
                    "  overflow: visible !important;",
                    "}",
                    (
                        f'.{key_class} [data-testid="stElementContainer"], '
                        f'.{key_class} [data-testid="stMarkdown"], '
                        f'.{key_class} [data-testid="stMarkdown"] > div {{'
                    ),
                    "  height: auto !important;",
                    "  min-height: 0 !important;",
                    "  overflow: visible !important;",
                    "}",
                ]
            )
        elif comp.dto.vertical_alignment == "center":
            rules.extend(
                [
                    (
                        f".{key_class}, "
                        f'.{key_class} > [data-testid="stVerticalBlock"], '
                        f'.{key_class} [data-testid="stVerticalBlockBorderWrapper"] > [data-testid="stVerticalBlock"] {{'
                    ),
                    "  justify-content: safe center !important;",
                    "}",
                ]
            )

        padding, inline_padding = comp.container_padding()
        rules.extend(
            [
                f".{key_class} {{",
                f"  padding: {padding}px;",
                f"  padding-inline: {inline_padding}px;",
                "}",
            ]
        )

        typography = (
            f".{key_class} p, .{key_class} label, .{key_class} button, .{key_class} button span, "
            f".{key_class} input, .{key_class} a, "
            f'.{key_class} [data-testid="stMetricValue"], '
            f'.{key_class} [data-testid="stMetricLabel"]'
        )
        text_color = comp.dto.element_text_color
        if theme == "light" and text_color.lower() == "#d4d4d8":
            text_color = "#342f2b"
        rules.extend(
            [
                f"{typography} {{",
                f"  color: {text_color} !important;",
                f"  -webkit-text-fill-color: {text_color} !important;",
                f"  font-weight: {comp.dto.element_font_weight} !important;",
                f"  font-style: {comp.dto.element_font_style} !important;",
            ]
        )
        font_size = comp.dto.element_font_size
        if font_size != "auto":
            rules.append(f"  font-size: {int(font_size)}px !important;")
        rules.append("}")
        rules.extend(comp.custom_css(key_class))

    rules.extend(
        [
            "@media (max-width: 760px) {",
            f"  {grid} {{",
            "    display: flex !important;",
            "    flex-direction: column;",
            f"    gap: {GRID_ROW_GAP}px !important;",
            "  }",
            f'  {grid} > [data-testid="stLayoutWrapper"] {{',
            "    width: 100%;",
            "    height: auto;",
            "    transform: none !important;",
            "  }",
            "}",
        ]
    )
    return "\n".join(rules)


def dashboard_grid_style(
    placements: list[dict[str, Any]],
    components: list[dict[str, Any]] | None = None,
    *,
    grid_key: str = "dashboard_grid",
    registry: ComponentRegistry | None = None,
    theme: str = "dark",
) -> str:
    """Wrap generated grid CSS in ``<style>...</style>`` tags for Streamlit markdown.

    Args:
        placements: Root grid placements produced by ``pack_components``.
        components: Full list of page components (root + nested) for card styling.
        grid_key: Streamlit container key scoping the CSS Grid selector.
        registry: Optional custom ``ComponentRegistry``.
        theme: Active dashboard theme (``"dark"`` or ``"light"``).

    Returns:
        HTML ``<style>`` block string.
    """
    css = dashboard_grid_css(
        placements,
        components,
        grid_key=grid_key,
        registry=registry,
        theme=theme,
    )
    return f"<style>\n{css}\n</style>"


def apply_filters(
    schema: dict[str, Any],
    datasets: dict[str, Any],
    page_id: str | None = None,
    *,
    registry: ComponentRegistry | None = None,
) -> dict[str, Any]:
    """Apply all page filters via their registered ``BaseFilterComponent`` classes.

    Args:
        schema: Validated dashboard schema dictionary.
        datasets: Mapping of ``datasetId -> unfiltered DataFrame``.
        page_id: Optional page ID to scope filter application.
        registry: Optional custom ``ComponentRegistry``.

    Returns:
        New mapping of ``datasetId -> filtered DataFrame``.
    """
    active_registry = registry or component_registry
    filtered = dict(datasets)
    filters = schema.get("filters", [])
    if page_id is not None:
        filters = [f for f in filters if f.get("pageId", DEFAULT_PAGE_ID) == page_id]

    for raw in sorted(filters, key=lambda item: item.get("order", 0)):
        ds_id = resolve_dataset_id(raw, datasets)
        if not ds_id or ds_id not in filtered:
            continue
        comp = active_registry.create(raw)
        if isinstance(comp, BaseFilterComponent):
            filtered[ds_id] = comp.apply_filter(datasets[ds_id], filtered[ds_id])
    return filtered


def render_dashboard(
    schema: dict[str, Any],
    datasets: dict[str, Any],
    page_id: str | None = None,
    navigation_pages: dict[str, Any] | None = None,
    *,
    registry: ComponentRegistry | None = None,
) -> None:
    """Render a single dashboard page in live Streamlit preview.

    Args:
        schema: Validated dashboard schema dictionary.
        datasets: Source datasets keyed by ``datasetId``.
        page_id: Page ID to render (``None`` renders all root components).
        navigation_pages: Optional map of ``pageId -> st.Page`` for page links.
        registry: Optional custom ``ComponentRegistry``.
    """
    active_registry = registry or component_registry
    placements = pack_components(
        components_from_schema(schema, page_id), registry=active_registry
    )
    if not placements or not datasets:
        return

    theme = str(schema.get("dashboard", {}).get("theme", "dark"))
    st.markdown(native_page_style(theme), unsafe_allow_html=True)
    st.markdown(
        dashboard_grid_style(
            placements,
            # Root placements control the page grid; the complete component
            # list is used only for each nested card's appearance rules.
            components_from_schema(schema, page_id, include_nested=True),
            registry=active_registry,
            theme=theme,
        ),
        unsafe_allow_html=True,
    )
    filtered_datasets = apply_filters(
        schema, datasets, page_id, registry=active_registry
    )
    root_ctx = PreviewContext(
        schema=schema,
        datasets=datasets,
        filtered_datasets=filtered_datasets,
        navigation_pages=navigation_pages or {},
        registry=active_registry,
        render_card=render_component_card,
    )

    with st.container(key="dashboard_grid"):
        for item in sorted(placements, key=lambda v: (v["y"], v["x"])):
            comp = active_registry.create(item["component"])
            root_ctx.render_child(
                comp,
                container_height=grid_pixel_height(item["h"]),
                grouped=False,
            )


def render_multipage_dashboard(
    schema: dict[str, Any],
    datasets: dict[str, Any],
    *,
    registry: ComponentRegistry | None = None,
) -> None:
    """Render a single-page or multi-page dashboard in live Streamlit preview.

    Args:
        schema: Dashboard schema dict.
        datasets: Source datasets keyed by id.
        registry: Component registry used to instantiate components.
    """
    active_registry = registry or component_registry
    pages = pages_from_schema(schema)
    if not needs_navigation(schema, registry=active_registry):
        render_dashboard(schema, datasets, pages[0]["id"], registry=active_registry)
        return

    navigation_pages: dict[str, Any] = {}
    for index, page in enumerate(pages):
        page_id = page["id"]

        def render_page(current_page_id: str = page_id) -> None:
            """Render the dashboard page bound to ``current_page_id``."""
            render_dashboard(
                schema,
                datasets,
                current_page_id,
                navigation_pages,
                registry=active_registry,
            )

        navigation_pages[page_id] = st.Page(
            render_page,
            title=page["title"],
            url_path=page_id,
            default=index == 0,
        )

    st.navigation(
        list(navigation_pages.values()),
        position="top" if len(pages) > 1 else "hidden",
    ).run()
