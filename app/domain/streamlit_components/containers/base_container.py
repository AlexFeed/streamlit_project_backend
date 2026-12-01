from typing import Any, ClassVar

from app.domain.streamlit_components.base_component import BaseComponent
from app.domain.streamlit_components.base_dto import DEFAULT_PAGE_ID, BaseComponentDTO


class BaseContainerComponent[TDto: BaseComponentDTO = BaseComponentDTO](
    BaseComponent[TDto]
):
    """Base class for container components (layout groups and tab groups).

    Fields:
        requires_dataset: Containers delegate dataset lookup to their children.
    """

    requires_dataset: ClassVar[bool] = False

    @classmethod
    def validate_in_dashboard(
        cls,
        component: BaseComponentDTO,
        *,
        page_ids: set[str],
        groups: dict[str, BaseComponentDTO],
    ) -> None:
        """Validate base invariants and forbid nesting containers inside containers.

        Args:
            component: Validated Pydantic DTO instance.
            page_ids: Set of valid page IDs declared on the dashboard.
            groups: Map of container component IDs to DTO instances.
        """
        # Containers cannot live inside another layout group or tab group.
        if component.parent_id:
            raise ValueError("Layout groups cannot be nested")
        super().validate_in_dashboard(component, page_ids=page_ids, groups=groups)

    def child_configs(self, schema: dict[str, Any]) -> list[dict[str, Any]]:
        """Return ordered child component configs belonging to this container.

        Args:
            schema: Dashboard schema dict containing ``filters`` and ``views``.

        Returns:
            Child config dicts on the same page, sorted by ``order``.
        """
        page_id = self.dto.page_id
        parent_id = self.dto.id
        items = [*schema.get("filters", []), *schema.get("views", [])]
        children = [
            item
            for item in items
            if item.get("pageId", DEFAULT_PAGE_ID) == page_id
            and item.get("parentId") == parent_id
        ]
        return sorted(children, key=lambda item: item.get("order", 0))
