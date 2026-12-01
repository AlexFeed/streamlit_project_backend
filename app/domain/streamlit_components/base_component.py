from abc import ABC, abstractmethod
from typing import Any, ClassVar, cast

from app.domain.streamlit_components.base_dto import BaseComponentDTO
from app.domain.streamlit_components.contexts import ExportContext, PreviewContext


class BaseComponent[TDto: BaseComponentDTO = BaseComponentDTO](ABC):
    """Base contract for every modular Streamlit dashboard component.

    To add a new component, subclass ``BaseComponent`` (or a category base like
    ``BaseCompactComponent`` / ``BaseFilterComponent`` / ``BaseChartComponent``),
    set ``component_type`` and ``dto_model``, implement ``render_preview`` and
    ``generate_code``, and register the class in ``component_registry``.

    Fields:
        component_type: Unique schema ``type`` discriminator.
        dto_model: Bound Pydantic ``BaseComponentDTO`` subclass.
        requires_dataset: Whether the component consumes a dataset DataFrame.
        min_width, min_height: Minimum grid width (columns) and height (pixels).
        has_card_chrome: Whether the grid height calculation adds ``CARD_CHROME_HEIGHT``
            for card header/padding chrome around the component body.
        dto: Validated Pydantic DTO instance holding typed component configuration.
    """

    component_type: ClassVar[str]
    dto_model: ClassVar[type[BaseComponentDTO]] = BaseComponentDTO
    requires_dataset: ClassVar[bool] = True
    min_width: ClassVar[int] = 2
    min_height: ClassVar[int] = 40
    has_card_chrome: ClassVar[bool] = True

    def __init__(self, config: BaseComponentDTO | dict[str, Any]) -> None:
        """Validate and store the component configuration as a typed DTO.

        Args:
            config: Component schema dictionary or an already-validated DTO instance.
        """
        # Single-pass boundary: raw dicts are validated and filled with defaults
        # through `dto_model` once here; pre-validated DTO instances are reused as-is.
        if isinstance(config, self.dto_model):
            validated = config
        else:
            validated = self.dto_model.model_validate(config)
        # Narrow `BaseComponentDTO` to the concrete subclass's `TDto` for static typing.
        self.dto: TDto = cast(TDto, validated)

    @classmethod
    def validate_in_dashboard(
        cls,
        component: BaseComponentDTO,
        *,
        page_ids: set[str],
        groups: dict[str, BaseComponentDTO],
    ) -> None:
        """Validate dashboard-level invariants (min height, parent group membership).

        Args:
            component: Validated Pydantic DTO instance.
            page_ids: Set of valid page IDs declared on the dashboard.
            groups: Map of container component IDs to DTO instances.

        Returns:
            None. Raises ``ValueError`` if validation fails.
        """
        if component.layout.height < cls.min_height:
            raise ValueError(
                f"Component height must be at least {cls.min_height} pixels"
            )
        if component.parent_id:
            parent = groups.get(component.parent_id)
            if parent is None or parent.page_id != component.page_id:
                raise ValueError(
                    "Component parent must be a layout group on the same page"
                )

    def state_key(self) -> str:
        """Return a deterministic Streamlit session-state key safe for CSS selectors.

        Returns:
            Key string derived from the component ``id``.
        """
        safe_id = "".join(
            ch if ch.isalnum() or ch == "_" else "_" for ch in self.dto.id
        )
        return f"builder_filter_{safe_id}"

    def container_key(self) -> str:
        """Return the Streamlit ``st.container(key=...)`` identifier for this card.

        Returns:
            Container key string.
        """
        return f"card_{self.state_key()}"

    def show_border(self) -> bool:
        """Return whether the component's outer container draws a visible border.

        Returns:
            ``True`` if a border should be drawn.
        """
        if self.dto.show_border is not None:
            return self.dto.show_border
        # Concrete DTOs override `surface` (e.g. "none" for text/containers), so it is the single default.
        return self.dto.surface == "card"

    def show_background(self) -> bool:
        """Return whether the component's outer container applies a card background.

        Returns:
            ``True`` if a background should be applied.
        """
        if self.dto.show_background is not None:
            return self.dto.show_background
        return self.dto.surface in {"soft", "card"}

    def container_padding(self) -> tuple[int, int]:
        """Return ``(padding, inline_padding)`` in pixels for CSS styling.

        Returns:
            Tuple of block and inline padding in pixels.
        """
        return self.dto.padding, self.dto.padding

    def custom_css(self, key_class: str) -> list[str]:
        """Return extra CSS lines specific to this component type, if any.

        Args:
            key_class: Container CSS class name (e.g. ``"st-key-card_..."``).

        Returns:
            List of CSS rule lines.
        """
        del key_class
        return []

    @abstractmethod
    def render_preview(self, ctx: PreviewContext) -> None:
        """Render the component inside live Streamlit preview.

        Args:
            ctx: Runtime preview context with resolved DataFrames and heights.

        Returns:
            None.
        """

    @abstractmethod
    def generate_code(self, ctx: ExportContext) -> list[str]:
        """Generate readable Python lines for this component inside exported ``app.py``.

        Args:
            ctx: Export context with DataFrame variable names and helper tracking.

        Returns:
            List of unindented Python statement lines.
        """


class BaseCompactComponent[TDto: BaseComponentDTO = BaseComponentDTO](
    BaseComponent[TDto]
):
    """Base class for compact widgets that support content-driven automatic height.

    Subclassed by filters, KPI metrics, progress bars, and text blocks so charts,
    tables, and containers do not carry auto-height flags or methods.

    Fields:
        has_card_chrome: Compact widgets omit chart card chrome height.
        default_height_mode: Default height mode when ``dto.height_mode`` is ``None``.
    """

    has_card_chrome: ClassVar[bool] = False
    default_height_mode: ClassVar[str] = "fixed"

    def automatic_height(self) -> int:
        """Estimate natural pixel height for compact auto-sized widgets.

        Returns:
            Height in pixels (defaults to the configured layout height).
        """
        return self.dto.layout.height
