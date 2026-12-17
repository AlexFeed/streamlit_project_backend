from typing import ClassVar, Literal

import streamlit as st
from pydantic import Field

from app.domain.streamlit_components.base_component import BaseComponent
from app.domain.streamlit_components.base_dto import BaseComponentDTO, Surface
from app.domain.streamlit_components.contexts import ExportContext, PreviewContext


class PageLinkDTO(BaseComponentDTO):
    """Pydantic DTO for multipage navigation buttons and links.

    Fields:
        type: Discriminator fixed to ``"page_link"``.
        surface: Defaults to ``"none"``.
        target_page_id: Destination page ID from ``schema.pages``.
        display_style: ``"button"`` or ``"link"``.
        button_color: Hex fill/border color (``#RRGGBB``) for button style.
    """

    type: Literal["page_link"]
    surface: Surface = "none"
    target_page_id: str = Field(min_length=1, alias="targetPageId")
    display_style: Literal["button", "link"] = Field(
        default="button", alias="displayStyle"
    )
    button_color: str = Field(
        default="#f47721", alias="buttonColor", pattern=r"^#[0-9a-fA-F]{6}$"
    )


class PageLinkComponent(BaseComponent[PageLinkDTO]):
    """Multipage navigation trigger rendered as a styled button or ``st.page_link``.

    Fields:
        component_type: ``"page_link"``.
        dto_model: ``PageLinkDTO``.
        requires_dataset: ``False``.
        requires_navigation: ``True`` (activates ``st.navigation``).
        compact_in_group: ``True`` (shrinks layout groups containing only compact widgets).
    """

    component_type: ClassVar[str] = "page_link"
    dto_model: ClassVar[type[BaseComponentDTO]] = PageLinkDTO
    compact_in_group: ClassVar[bool] = True
    requires_dataset: ClassVar[bool] = False
    requires_navigation: ClassVar[bool] = True
    has_card_chrome: ClassVar[bool] = False

    @classmethod
    def validate_in_dashboard(
        cls,
        component: BaseComponentDTO,
        *,
        page_ids: set[str],
        groups: dict[str, BaseComponentDTO],
    ) -> None:
        """Validate base invariants plus verify that ``target_page_id`` exists in ``page_ids``.

        Args:
            component: Validated ``PageLinkDTO`` instance.
            page_ids: Set of page IDs declared on the dashboard.
            groups: Map of container component IDs to DTO instances.
        """
        super().validate_in_dashboard(component, page_ids=page_ids, groups=groups)
        if (
            isinstance(component, PageLinkDTO)
            and component.target_page_id not in page_ids
        ):
            raise ValueError(f'Target page "{component.target_page_id}" does not exist')

    def container_padding(self) -> tuple[int, int]:
        """Use zero container padding so full-bleed navigation buttons fill their cell.

        Returns:
            ``(0, 0)`` padding tuple.
        """
        return 0, 0

    def custom_css(self, key_class: str) -> list[str]:
        """Style full-bleed navigation buttons with their configured colors.

        Args:
            key_class: Container CSS class name.

        Returns:
            CSS rule lines for button style, or an empty list for link style.
        """
        if self.dto.display_style != "button":
            return []
        button_color = self.dto.button_color
        text_color = self.dto.element_text_color
        return [
            f'.{key_class} > [data-testid="stVerticalBlock"],',
            f'.{key_class} [data-testid="stElementContainer"],',
            f'.{key_class} [data-testid="stButton"] {{',
            "  width: 100% !important;",
            "  height: 100% !important;",
            "}",
            f'.{key_class} [data-testid="stButton"] button,',
            f'.{key_class} [data-testid="stButton"] button p,',
            f'.{key_class} [data-testid="stButton"] button span {{',
            "  width: 100% !important;",
            "  height: 100% !important;",
            f"  background: {button_color} !important;",
            f"  border-color: {button_color} !important;",
            f"  color: {text_color} !important;",
            f"  -webkit-text-fill-color: {text_color} !important;",
            "}",
        ]

    def render_preview(self, ctx: PreviewContext) -> None:
        """Render the navigation button or ``st.page_link`` in live preview.

        Args:
            ctx: Preview context with the ``navigation_pages`` lookup.
        """
        target_page = ctx.navigation_pages.get(self.dto.target_page_id)
        if target_page is None:
            st.warning("Страница для перехода не найдена.")
            return

        label = self.dto.title or "Открыть страницу"
        if self.dto.display_style == "link":
            st.page_link(
                target_page,
                label=label,
                width=self.dto.content_width,
            )
        elif st.button(
            label,
            key=f"navigate_{self.state_key()}",
            type="primary",
            width=self.dto.content_width,
        ):
            st.switch_page(target_page)

    def generate_code(self, ctx: ExportContext) -> list[str]:
        """Generate direct ``st.page_link`` or ``st.button`` + ``st.switch_page`` code.

        Args:
            ctx: Export context with the ``page_vars`` page-variable lookup.

        Returns:
            Python source lines (without indentation) for this component.
        """
        target_var = ctx.page_vars.get(self.dto.target_page_id)
        if not target_var:
            return ["st.warning('Страница для перехода не найдена.')"]

        label = self.dto.title or "Открыть страницу"
        width = self.dto.content_width
        if self.dto.display_style == "link":
            return [f"st.page_link({target_var}, label={label!r}, width={width!r})"]

        btn_key = f"navigate_{self.state_key()}"
        return [
            f"if st.button({label!r}, key={btn_key!r}, type='primary', width={width!r}):",
            f"    st.switch_page({target_var})",
        ]
