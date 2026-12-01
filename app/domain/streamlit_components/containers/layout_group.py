from typing import Any, ClassVar, Literal

import streamlit as st
from pydantic import Field

from app.domain.streamlit_components.base_component import (
    BaseCompactComponent,
    BaseComponent,
)
from app.domain.streamlit_components.base_dto import BaseComponentDTO, Surface
from app.domain.streamlit_components.containers.base_container import (
    BaseContainerComponent,
)
from app.domain.streamlit_components.contexts import ExportContext, PreviewContext


class LayoutGroupDTO(BaseComponentDTO):
    """Pydantic DTO for horizontal or vertical flex layout groups.

    Fields:
        type: Discriminator fixed to ``"layout_group"``.
        direction: ``"vertical"`` or ``"horizontal"``.
        gap, padding: Inner spacing and padding in pixels (0..32).
        horizontal_alignment, vertical_alignment, wrap: Flex alignment and wrapping.
    """

    type: Literal["layout_group"]
    surface: Surface = "none"
    direction: Literal["vertical", "horizontal"] = "vertical"
    gap: int = Field(default=8, ge=0, le=32)
    padding: int = Field(default=8, ge=0, le=32)
    horizontal_alignment: Literal["left", "center", "right", "distribute"] = Field(
        default="left", alias="horizontalAlignment"
    )
    vertical_alignment: Literal["top", "center", "bottom", "distribute"] = Field(
        default="top", alias="verticalAlignment"
    )
    wrap: bool = True


class LayoutGroupComponent(BaseContainerComponent[LayoutGroupDTO]):
    """Horizontal or vertical flex container arranging nested child components.

    Fields:
        component_type: ``"layout_group"``.
        dto_model: ``LayoutGroupDTO``.
        has_card_chrome: ``True``.
    """

    component_type: ClassVar[str] = "layout_group"
    dto_model: ClassVar[type[BaseComponentDTO]] = LayoutGroupDTO
    has_card_chrome: ClassVar[bool] = True

    @staticmethod
    def _is_compact_child(child: BaseComponent[Any]) -> bool:
        """Return whether ``child`` shrinks a layout group to content height."""
        # Non-compact widgets like PageLink can still opt into compact group sizing via `compact_in_group`.
        return isinstance(child, BaseCompactComponent) or bool(
            getattr(child, "compact_in_group", False)
        )

    def render_preview(self, ctx: PreviewContext) -> None:
        """Render the outer group box, optional heading, and flex-arranged children.

        Args:
            ctx: Preview context carrying schema, datasets, and registry.
        """
        if ctx.registry is None:
            return
        child_objs = [
            ctx.registry.create(child) for child in self.child_configs(ctx.schema)
        ]
        all_compact = bool(child_objs) and all(
            self._is_compact_child(c) for c in child_objs
        )
        group_height: Any = (
            "content"
            if all_compact or ctx.container_height is None
            else ctx.container_height
        )
        gap = self.dto.gap

        with st.container(
            height=group_height,
            border=self.show_border(),
            key=self.container_key(),
        ):
            title = self.dto.title.strip()
            if title:
                st.markdown(f"**{title}**")
            with st.container(
                horizontal=self.dto.direction == "horizontal",
                wrap=self.dto.wrap,
                horizontal_alignment=self.dto.horizontal_alignment,
                vertical_alignment=self.dto.vertical_alignment,
                gap=None if gap == 0 else gap,
            ):
                for child in child_objs:
                    ctx.render_child(child, container_height=None, grouped=True)

    def generate_code(self, ctx: ExportContext) -> list[str]:
        """Generate nested ``st.container`` blocks for this layout group and its children.

        Args:
            ctx: Export context carrying schema, dataset variables, and registry.

        Returns:
            Generated Python source lines (empty if no registry is available).
        """
        if ctx.registry is None:
            return []
        child_objs = [
            ctx.registry.create(child) for child in self.child_configs(ctx.schema)
        ]
        all_compact = bool(child_objs) and all(
            self._is_compact_child(c) for c in child_objs
        )
        group_height: Any = "content" if all_compact else ctx.container_height
        gap = self.dto.gap
        title = self.dto.title.strip()

        lines = [
            f"# Layout Group: {title or self.dto.id}",
            f"with st.container(height={group_height!r}, border={self.show_border()!r}, key={self.container_key()!r}):",
        ]
        if title:
            lines.append(f"    st.markdown({f'**{title}**'!r})")

        inner_args = (
            f"horizontal={(self.dto.direction == 'horizontal')!r}, "
            f"wrap={self.dto.wrap!r}, "
            f"horizontal_alignment={self.dto.horizontal_alignment!r}, "
            f"vertical_alignment={self.dto.vertical_alignment!r}, "
            f"gap={(None if gap == 0 else gap)!r}"
        )
        lines.append(f"    with st.container({inner_args}):")
        if not child_objs:
            lines.append("        pass")
            return lines

        for index, child in enumerate(child_objs):
            if index > 0:
                lines.append("")
            for line in ctx.generate_child(child, container_height=None, grouped=True):
                lines.append(f"        {line}" if line else "")
        return lines
