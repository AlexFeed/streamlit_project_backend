from typing import Any, ClassVar, Literal

import streamlit as st
from pydantic import BaseModel, Field

from app.domain.streamlit_components.base_component import BaseCompactComponent
from app.domain.streamlit_components.base_dto import (
    GRID_ROW_GAP,
    BaseComponentDTO,
    Surface,
)
from app.domain.streamlit_components.containers.base_container import (
    BaseContainerComponent,
)
from app.domain.streamlit_components.contexts import ExportContext, PreviewContext


class TabDefinition(BaseModel):
    """Single tab definition inside a ``TabGroupDTO`` (``id``, ``label``)."""

    id: str = Field(min_length=1)
    label: str = Field(min_length=1)


class TabGroupDTO(BaseComponentDTO):
    """Pydantic DTO for tabbed multi-panel containers.

    Fields:
        type: Discriminator fixed to ``"tab_group"``.
        tabs: Ordered list of 1..8 ``TabDefinition`` entries.
        active_tab_id: Optional editor-selected tab ID.
        gap, padding: Inner spacing and padding in pixels (0..32).
    """

    type: Literal["tab_group"]
    surface: Surface = "none"
    tabs: list[TabDefinition] = Field(min_length=1, max_length=8)
    active_tab_id: str = Field(default="", alias="activeTabId")
    gap: int = Field(default=8, ge=0, le=32)
    padding: int = Field(default=8, ge=0, le=32)


class TabGroupComponent(BaseContainerComponent[TabGroupDTO]):
    """Tabbed container rendering child components across ``st.tabs`` and column rows.

    Fields:
        component_type: ``"tab_group"``.
        dto_model: ``TabGroupDTO``.
        min_width: 3 columns.
        has_card_chrome: ``False``.
    """

    component_type: ClassVar[str] = "tab_group"
    dto_model: ClassVar[type[BaseComponentDTO]] = TabGroupDTO
    min_width: ClassVar[int] = 3
    has_card_chrome: ClassVar[bool] = False

    def custom_css(self, key_class: str) -> list[str]:
        """Hide overflow on fixed tab-group wrappers to avoid internal scrollbars.

        Args:
            key_class: Container CSS class name.

        Returns:
            List of CSS rule lines.
        """
        return [
            f".{key_class} {{",
            "  overflow: hidden !important;",
            "}",
            f'.{key_class}[data-testid="stVerticalBlockBorderWrapper"],',
            f'.{key_class} [data-testid="stVerticalBlockBorderWrapper"] {{',
            "  overflow: hidden !important;",
            "}",
        ]

    @staticmethod
    def _pack_rows(
        children: list[dict[str, Any]],
    ) -> list[list[tuple[dict[str, Any], int]]]:
        """Group child configs into 12-column rows for ``st.columns`` layout.

        Args:
            children: Ordered child component configs belonging to a single tab.

        Returns:
            List of rows, each containing ``(child_config, column_width)`` pairs.
        """
        rows: list[list[tuple[dict[str, Any], int]]] = []
        current: list[tuple[dict[str, Any], int]] = []
        occupied = 0
        for child in children:
            width = max(2, min(12, int(child.get("layout", {}).get("width", 6))))
            if current and occupied + width > 12:
                rows.append(current)
                current, occupied = [], 0
            current.append((child, width))
            occupied += width
        if current:
            rows.append(current)
        return rows

    @staticmethod
    def _partition_tabs(
        tabs: list[TabDefinition],
        children: list[dict[str, Any]],
    ) -> list[tuple[TabDefinition, list[dict[str, Any]]]]:
        """Assign each child component to its tab (unknown ``tabId`` falls back to tab 0).

        Args:
            tabs: Validated ``TabDefinition`` entries from ``self.dto.tabs``.
            children: Ordered child component configs belonging to the tab group.

        Returns:
            List of ``(tab, tab_children)`` pairs in tab order.
        """
        # `self.dto.tabs` holds validated TabDefinition models (`.id`, `.label`), not raw dicts.
        valid_ids = {tab.id for tab in tabs}
        fallback = tabs[0].id
        return [
            (
                tab,
                [
                    c
                    for c in children
                    if (c.get("tabId") if c.get("tabId") in valid_ids else fallback)
                    == tab.id
                ],
            )
            for tab in tabs
        ]

    def render_preview(self, ctx: PreviewContext) -> None:
        """Render ``st.tabs`` and column-packed children in live preview.

        Args:
            ctx: Preview context carrying schema, datasets, and registry.
        """
        tabs = self.dto.tabs
        if ctx.registry is None or not tabs:
            return
        children = self.child_configs(ctx.schema)
        container_height = ctx.container_height or self.dto.layout.height

        with st.container(
            key=self.container_key(),
            height="content",
            border=self.show_border(),
        ):
            tab_boxes = st.tabs([tab.label for tab in tabs])
            for (_, tab_children), tab_box in zip(
                self._partition_tabs(tabs, children), tab_boxes, strict=False
            ):
                with tab_box:
                    rows = self._pack_rows(tab_children)
                    # Streamlit tabs and chart wrappers add their own vertical chrome.
                    # Reserve it here so the fixed dashboard card never needs an
                    # internal scrollbar just to fit otherwise correctly-sized charts.
                    usable = max(
                        120,
                        container_height - 72 - max(0, len(rows) - 1) * GRID_ROW_GAP,
                    )
                    row_height = max(120, usable // max(1, len(rows)))

                    for row in rows:
                        cols = st.columns([w for _, w in row], gap="small")
                        for col, (raw, _) in zip(cols, row, strict=False):
                            with col:
                                child = ctx.registry.create(raw)
                                child_height = (
                                    None
                                    if (
                                        isinstance(child, BaseCompactComponent)
                                        or not child.requires_dataset
                                    )
                                    else row_height
                                )
                                ctx.render_child(
                                    child,
                                    container_height=child_height,
                                    grouped=True,
                                )

    def generate_code(self, ctx: ExportContext) -> list[str]:
        """Generate readable ``st.tabs`` and ``st.columns`` Python blocks for export.

        Args:
            ctx: Export context carrying schema, dataset variables, and registry.

        Returns:
            Generated Python source lines (empty if no tabs or registry).
        """
        tabs = self.dto.tabs
        if ctx.registry is None or not tabs:
            return []
        children = self.child_configs(ctx.schema)
        container_height = ctx.container_height or self.dto.layout.height
        tab_labels = [tab.label for tab in tabs]
        tab_vars = [f"_tab_{i + 1}" for i in range(len(tabs))]
        tab_unpack = (
            f"({tab_vars[0]},) = st.tabs({tab_labels!r})"
            if len(tab_vars) == 1
            else f"{', '.join(tab_vars)} = st.tabs({tab_labels!r})"
        )
        title = self.dto.title.strip() or self.dto.id
        lines = [
            f"# Tab Group: {title}",
            f"with st.container(key={self.container_key()!r}, height='content', border={self.show_border()!r}):",
            f"    {tab_unpack}",
        ]

        for tab_var, (_, tab_children) in zip(
            tab_vars, self._partition_tabs(tabs, children), strict=True
        ):
            lines.append(f"    with {tab_var}:")
            rows = self._pack_rows(tab_children)
            if not rows:
                lines.append("        pass")
                continue

            usable = max(
                120, container_height - 72 - max(0, len(rows) - 1) * GRID_ROW_GAP
            )
            row_height = max(120, usable // max(1, len(rows)))

            for r_idx, row in enumerate(rows):
                widths = [w for _, w in row]
                col_vars = [
                    f"_col_{r_idx + 1}_{c_idx + 1}" for c_idx in range(len(row))
                ]
                col_unpack = (
                    f"({col_vars[0]},)" if len(col_vars) == 1 else ", ".join(col_vars)
                )
                lines.append(
                    f"        {col_unpack} = st.columns({widths!r}, gap='small')"
                )
                for col_var, (raw, _) in zip(col_vars, row, strict=True):
                    child = ctx.registry.create(raw)
                    child_height = (
                        None
                        if (
                            isinstance(child, BaseCompactComponent)
                            or not child.requires_dataset
                        )
                        else row_height
                    )
                    lines.append(f"        with {col_var}:")
                    for line in ctx.generate_child(
                        child,
                        container_height=child_height,
                        grouped=True,
                    ):
                        lines.append(f"            {line}" if line else "")
        return lines
