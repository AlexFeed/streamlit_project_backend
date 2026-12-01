import html
import math
from typing import ClassVar, Literal

import streamlit as st
from pydantic import Field

from app.domain.streamlit_components.base_component import BaseCompactComponent
from app.domain.streamlit_components.base_dto import (
    GRID_COLUMNS,
    BaseComponentDTO,
    Surface,
)
from app.domain.streamlit_components.contexts import ExportContext, PreviewContext


class TextDTO(BaseComponentDTO):
    """Pydantic DTO for Markdown and custom-styled static text blocks.

    Fields:
        type: Discriminator fixed to ``"text"``.
        surface: Defaults to ``"none"``.
        content: Non-empty Markdown or plain text body.
        font_size, font_weight, font_style, color, text_align: Custom typography overrides.
    """

    type: Literal["text"]
    surface: Surface = "none"
    content: str = Field(min_length=1)
    font_size: int = Field(default=16, alias="fontSize", ge=12, le=32)
    font_weight: Literal["normal", "bold"] = Field(default="normal", alias="fontWeight")
    font_style: Literal["normal", "italic"] = Field(default="normal", alias="fontStyle")
    color: str = Field(default="#d4d4d8", pattern=r"^#[0-9a-fA-F]{6}$")
    text_align: Literal["left", "center", "right"] = Field(
        default="left", alias="textAlign"
    )


class TextComponent(BaseCompactComponent[TextDTO]):
    """Static Markdown or HTML-styled text block with automatic line-wrapping height.

    Fields:
        component_type: ``"text"``.
        dto_model: ``TextDTO``.
        default_height_mode: ``"auto"``.
        requires_dataset: ``False``.
    """

    component_type: ClassVar[str] = "text"
    dto_model: ClassVar[type[BaseComponentDTO]] = TextDTO
    requires_dataset: ClassVar[bool] = False
    default_height_mode: ClassVar[str] = "auto"

    def automatic_height(self) -> int:
        """Estimate wrapped text height in pixels from content length, font size, and width.

        Returns:
            Estimated pixel height including title and card padding.
        """
        padding = max(0, self.dto.padding) * 2
        font_size = max(8, self.dto.font_size)
        width = max(2, min(GRID_COLUMNS, self.dto.layout.width))
        available_width = max(64, width * 96 - padding)
        lines = self.dto.content.splitlines() or [""]
        content_lines = sum(
            max(1, math.ceil(len(line) * font_size * 0.58 / available_width))
            for line in lines
        )
        title_lines = 1 if self.dto.title else 0
        line_height = max(24, font_size * 1.5)
        return math.ceil(content_lines * line_height + title_lines * 20 + padding)

    def container_padding(self) -> tuple[int, int]:
        """Return block and inline padding, ensuring a minimum 4 px inset when bordered.

        Returns:
            Tuple of ``(padding, inline_padding)`` in pixels.
        """
        padding = self.dto.padding
        inline = max(padding, 4) if self.show_border() else padding
        return padding, inline

    def _uses_default_style(self) -> bool:
        """Return ``True`` when typography settings match defaults and plain Markdown suffices.

        Returns:
            ``True`` if all typography options equal their default values.
        """
        return (
            self.dto.font_size == 16
            and self.dto.font_weight == "normal"
            and self.dto.font_style == "normal"
            and self.dto.color.lower() == "#d4d4d8"
            and self.dto.text_align == "left"
        )

    def _styled_html(self) -> str:
        """Build an HTML-escaped ``<div>`` applying custom font size, weight, style, and color.

        Returns:
            Safe inline-styled HTML string for ``st.markdown(..., unsafe_allow_html=True)``.
        """
        safe_content = html.escape(self.dto.content).replace("\n", "<br>")
        style = "; ".join(
            [
                f"font-size: {self.dto.font_size}px",
                f"font-weight: {self.dto.font_weight}",
                f"font-style: {self.dto.font_style}",
                f"color: {self.dto.color}",
                f"text-align: {self.dto.text_align}",
                "line-height: 1.5",
                "white-space: pre-wrap",
                "overflow-wrap: anywhere",
            ]
        )
        return f'<div style="{style}">{safe_content}</div>'

    def render_preview(self, ctx: PreviewContext) -> None:
        """Render the text title and Markdown or styled HTML body in live preview.

        Args:
            ctx: Preview context (unused; text needs no dataset).
        """
        del ctx
        if self.dto.title:
            st.markdown(f"**{self.dto.title}**")
        if self._uses_default_style():
            st.markdown(self.dto.content)
        else:
            st.markdown(self._styled_html(), unsafe_allow_html=True)

    def generate_code(self, ctx: ExportContext) -> list[str]:
        """Generate direct ``st.markdown`` calls without extra helper dependencies.

        Args:
            ctx: Export context (unused; text needs no dataset).

        Returns:
            Python source lines (without indentation) for this component.
        """
        del ctx
        lines: list[str] = []
        if self.dto.title:
            lines.append(f"st.markdown({f'**{self.dto.title}**'!r})")
        if self._uses_default_style():
            lines.append(f"st.markdown({self.dto.content!r})")
        else:
            lines.append(
                f"st.markdown({self._styled_html()!r}, unsafe_allow_html=True)"
            )
        return lines
