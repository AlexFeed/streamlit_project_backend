from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Aggregation = Literal["none", "sum", "mean", "count", "min", "max"]
SortOrder = Literal["none", "asc", "desc"]
FilterWidget = Literal["selectbox", "radio", "segmented", "pills", "multiselect"]
Surface = Literal["none", "soft", "card"]

DEFAULT_PAGE_ID = "page-main"
GRID_COLUMNS = 12
GRID_ROW_HEIGHT = 20
# Keep the generated Streamlit layout visually identical to the editor canvas.
# Horizontal and vertical neighbours use the same minimum 8 px gap.
GRID_COLUMN_GAP = 8
GRID_ROW_GAP = 8
CARD_CHROME_HEIGHT = 96
# Space used by the component title, Streamlit block gap and card padding.
# It must not be handed to the chart itself or the fixed card starts scrolling.
STREAMLIT_CHROME_HEIGHT = 76
ALL_VALUES_LABEL = "Все значения"


class LayoutDTO(BaseModel):
    """Grid placement and pixel size DTO for a dashboard component.

    Fields:
        width: Column span on the 12-column grid (1..12).
        height: Requested height in pixels (40..720).
        x: Optional 0-based starting grid column (0..11).
        y: Optional 0-based starting grid row (>= 0).
    """

    width: int = Field(default=6, ge=1, le=12)
    # Compact text can be one 40-48px row. Component-level validation keeps
    # charts, tables, and containers at their larger minimums.
    height: int = Field(default=320, ge=40, le=720)
    x: int | None = Field(default=None, ge=0, le=11)
    y: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def component_must_fit_grid(self) -> Self:
        """Ensure the component column span does not exceed the 12-column grid.

        Returns:
            Validated ``LayoutDTO`` instance.
        """
        if self.x is not None and self.x + self.width > 12:
            raise ValueError("Component layout must fit within the 12-column grid")
        return self


class BaseComponentDTO(BaseModel):
    """Base Pydantic DTO shared by every dashboard filter and view component.

    Fields:
        id, type, order, layout, title: Identity, ordering, placement, and heading.
        page_id, dataset_id, parent_id, tab_id: Page, dataset, and container links.
        surface, show_border, show_background, padding, spacing: Card appearance.
        content_alignment, vertical_alignment, content_width, height_mode: Sizing.
        element_font_size, element_text_color, element_font_weight, element_font_style: Typography.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    id: str
    type: str
    page_id: str = Field(default=DEFAULT_PAGE_ID, alias="pageId")
    dataset_id: str | None = Field(default=None, alias="datasetId")
    parent_id: str | None = Field(default=None, alias="parentId")
    tab_id: str | None = Field(default=None, alias="tabId")
    surface: Surface = "card"
    show_border: bool | None = Field(default=None, alias="showBorder")
    show_background: bool | None = Field(default=None, alias="showBackground")
    content_alignment: Literal["left", "center", "right"] = Field(
        default="left", alias="contentAlignment"
    )
    vertical_alignment: Literal["top", "center", "bottom"] = Field(
        default="top", alias="verticalAlignment"
    )
    padding: int = Field(default=12, ge=0, le=32)
    spacing: int = Field(default=0, ge=0, le=16)
    content_width: Literal["content", "stretch"] = Field(
        default="stretch", alias="contentWidth"
    )
    height_mode: Literal["auto", "fixed"] | None = Field(
        default=None, alias="heightMode"
    )
    element_font_size: str | int = Field(default="auto", alias="elementFontSize")
    element_text_color: str = Field(
        default="#d4d4d8",
        alias="elementTextColor",
        pattern=r"^#[0-9a-fA-F]{6}$",
    )
    element_font_weight: Literal["normal", "bold"] = Field(
        default="normal", alias="elementFontWeight"
    )
    element_font_style: Literal["normal", "italic"] = Field(
        default="normal", alias="elementFontStyle"
    )
    order: int = Field(ge=1)
    layout: LayoutDTO = Field(default_factory=LayoutDTO)
    title: str = ""

    @field_validator("element_font_size")
    @classmethod
    def validate_element_font_size(cls, value: Any) -> str | int:
        """Accept ``"auto"`` or one of the supported pixel font sizes.

        Args:
            value: Raw font size from the schema.

        Returns:
            ``"auto"`` or the font size as an ``int``.
        """
        if value == "auto":
            return value
        try:
            numeric = int(value)
        except (TypeError, ValueError) as error:
            raise ValueError("Unsupported element font size") from error
        if numeric not in {12, 14, 16, 18, 20, 24, 28, 32}:
            raise ValueError("Unsupported element font size")
        return numeric
