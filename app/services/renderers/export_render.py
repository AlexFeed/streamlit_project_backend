from typing import Any

from app.domain.streamlit_components import (
    DEFAULT_PAGE_ID,
    BaseFilterComponent,
    ComponentRegistry,
    ExportContext,
    component_registry,
    components_from_schema,
    dashboard_grid_css,
    generate_component_card,
    grid_pixel_height,
    native_page_css,
    needs_navigation,
    pack_components,
    pages_from_schema,
    resolve_dataset_id,
    safe_identifier,
    unique_identifier,
)


def _page_grid_key(page_id: str, multipage: bool) -> str:
    """Return the Streamlit container key for a page's root CSS Grid.

    Args:
        page_id: Page identifier from ``schema["pages"]``.
        multipage: When ``True``, suffix the key with ``page_id`` so all pages can
            coexist in one ``styles.css`` file without grid-row rule collisions.

    Returns:
        Streamlit ``st.container(key=...)`` string.
    """
    if not multipage:
        return "dashboard_grid"
    return f"dashboard_grid_{safe_identifier(page_id, 'page')}"


def render_export_styles(
    schema: dict[str, Any],
    *,
    registry: ComponentRegistry = component_registry,
) -> str:
    """Build standalone ``styles.css`` containing global theme and per-page grid CSS.

    Args:
        schema: Validated dashboard schema dictionary.
        registry: Component registry used to pack placements and collect card CSS.

    Returns:
        Complete CSS text ready to write into ``styles.css``.
    """
    pages = pages_from_schema(schema)
    multipage = needs_navigation(schema, registry=registry)
    theme = str(schema.get("dashboard", {}).get("theme", "dark"))
    sections = [native_page_css(theme)]

    # Emit an independent grid-template-rows block per page; multipage apps scope
    # each block by page-specific grid key so switching pages keeps exact grid height.
    for page in pages:
        page_id = page["id"]
        placements = pack_components(
            components_from_schema(schema, page_id),
            registry=registry,
        )
        if not placements:
            continue
        sections.append(
            dashboard_grid_css(
                placements,
                components_from_schema(schema, page_id, include_nested=True),
                grid_key=_page_grid_key(page_id, multipage),
                registry=registry,
                theme=theme,
            )
        )

    return "\n\n".join(sections) + "\n"


def _emit_page_body(
    schema: dict[str, Any],
    page_id: str,
    *,
    grid_key: str,
    dataset_vars: dict[str, str],
    page_vars: dict[str, str],
    registry: ComponentRegistry,
    helpers: set[str],
    chart_types: set[str],
) -> list[str]:
    """Emit unindented filter and component-grid Python statements for one page.

    Args:
        schema: Validated dashboard schema dictionary.
        page_id: Target page identifier.
        grid_key: Container key matching this page's grid selector in ``styles.css``.
        dataset_vars: Map of ``datasetId -> unfiltered DataFrame variable name``.
        page_vars: Map of ``pageId -> st.Page variable name`` for page links.
        registry: Component registry used to instantiate filters and views.
        helpers: Mutable accumulator of tree-shaken helper names required by components.
        chart_types: Mutable accumulator of Vega-Lite chart types used on the dashboard.

    Returns:
        List of unindented Python lines for the page body.
    """
    placements = pack_components(
        components_from_schema(schema, page_id),
        registry=registry,
    )
    if not placements or not dataset_vars:
        return []

    page_filters = sorted(
        [
            flt
            for flt in schema.get("filters", [])
            if flt.get("pageId", DEFAULT_PAGE_ID) == page_id
        ],
        key=lambda item: item.get("order", 0),
    )

    # Copy only datasets targeted by filters on this page; unfiltered datasets are
    # referenced directly by views so generated code stays concise.
    filtered_vars = dict(dataset_vars)
    filter_targets: list[tuple[dict[str, Any], str, str]] = []
    copied_datasets: set[str] = set()
    lines: list[str] = []

    for raw_filter in page_filters:
        ds_id = resolve_dataset_id(raw_filter, dataset_vars)
        if not ds_id or ds_id not in dataset_vars:
            continue
        source_var = dataset_vars[ds_id]
        filtered_var = f"{source_var}_filtered"
        filtered_vars[ds_id] = filtered_var
        if ds_id not in copied_datasets:
            copied_datasets.add(ds_id)
            lines.append(f"{filtered_var} = {source_var}.copy()")
        filter_targets.append((raw_filter, source_var, filtered_var))

    # Shared context accumulates helper names and chart types across all components
    # so generator_service can tree-shake the # --- Helpers --- section afterwards.
    ctx = ExportContext(
        schema=schema,
        dataset_vars=dataset_vars,
        filtered_vars=filtered_vars,
        page_vars=page_vars,
        registry=registry,
        helpers=helpers,
        chart_types=chart_types,
        generate_card=generate_component_card,
    )

    # Apply active session-state filter values before rendering the page grid so
    # charts, metrics, and tables see the filtered DataFrame on the same rerun.
    for raw_filter, source_var, filtered_var in filter_targets:
        comp = registry.create(raw_filter)
        if isinstance(comp, BaseFilterComponent):
            lines.extend(comp.generate_filter_code(ctx, source_var, filtered_var))

    if lines:
        lines.append("")

    # Render root cards in reading order (top-to-bottom, left-to-right) inside the
    # keyed CSS Grid container.
    lines.append(f"with st.container(key={grid_key!r}):")
    ordered_placements = sorted(placements, key=lambda v: (v["y"], v["x"]))
    for index, item in enumerate(ordered_placements):
        if index > 0:
            lines.append("")
        comp = registry.create(item["component"])
        card_lines = ctx.generate_child(
            comp,
            container_height=grid_pixel_height(item["h"]),
            grouped=False,
        )
        for card_line in card_lines:
            lines.append(f"    {card_line}" if card_line else "")

    return lines


def render_export_dashboard_code(
    schema: dict[str, Any],
    *,
    dataset_vars: dict[str, str],
    registry: ComponentRegistry = component_registry,
) -> tuple[list[str], set[str], set[str]]:
    """Generate clean, unrolled Streamlit Python code for every page in ``schema``.

    Args:
        schema: Validated dashboard schema dictionary.
        dataset_vars: Map of ``datasetId -> DataFrame variable name`` (e.g. ``"df_sales"``).
        registry: Component registry used to emit each component's code.

    Returns:
        Tuple ``(body_lines, used_helpers, used_chart_types)`` for assembling ``app.py``.
    """
    pages = pages_from_schema(schema)
    multipage = needs_navigation(schema, registry=registry)
    helpers: set[str] = set()
    chart_types: set[str] = set()

    if not multipage:
        body = _emit_page_body(
            schema,
            pages[0]["id"],
            grid_key="dashboard_grid",
            dataset_vars=dataset_vars,
            page_vars={},
            registry=registry,
            helpers=helpers,
            chart_types=chart_types,
        )
        return [*body, ""], helpers, chart_types

    # Allocate readable, unique Python identifiers for every page function and st.Page variable.
    used_slugs: set[str] = set()
    page_entries: list[tuple[dict[str, Any], str, str]] = []
    page_vars: dict[str, str] = {}
    for index, page in enumerate(pages, start=1):
        slug = unique_identifier(
            page.get("title") or page["id"],
            f"page_{index}",
            used_slugs,
        )
        fn_name = f"render_page_{slug}"
        var_name = f"page_{slug}"
        page_entries.append((page, fn_name, var_name))
        page_vars[page["id"]] = var_name

    # Emit one top-level render function per page, then register all st.Page objects
    # and start Streamlit's native navigation router.
    lines: list[str] = []
    for page, fn_name, _ in page_entries:
        page_body = _emit_page_body(
            schema,
            page["id"],
            grid_key=_page_grid_key(page["id"], multipage=True),
            dataset_vars=dataset_vars,
            page_vars=page_vars,
            registry=registry,
            helpers=helpers,
            chart_types=chart_types,
        )
        lines.append(f"def {fn_name}() -> None:")
        if not page_body:
            lines.append("    pass")
        else:
            for body_line in page_body:
                lines.append(f"    {body_line}" if body_line else "")
        lines.extend(["", ""])

    for index, (page, fn_name, var_name) in enumerate(page_entries):
        lines.append(
            f"{var_name} = st.Page({fn_name}, title={page['title']!r}, "
            f"url_path={page['id']!r}, default={(index == 0)!r})"
        )

    nav_list = ", ".join(var_name for _, _, var_name in page_entries)
    position = "top" if len(pages) > 1 else "hidden"
    lines.extend(
        [
            "",
            f"st.navigation([{nav_list}], position={position!r}).run()",
            "",
        ]
    )
    return lines, helpers, chart_types
