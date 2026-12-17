from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SerializeAsAny,
    field_validator,
    model_validator,
)

from app.domain.streamlit_components import (
    DEFAULT_PAGE_ID,
    Aggregation,
    AreaChartDTO,
    BarChartDTO,
    BaseChartDTO,
    BaseComponentDTO,
    BaseContainerComponent,
    DataControlFilterDTO,
    FilterWidget,
    LayoutDTO,
    LayoutGroupDTO,
    LineChartDTO,
    MetricDTO,
    PageLinkDTO,
    ProgressDTO,
    ScatterPlotDTO,
    SelectboxFilterDTO,
    SortOrder,
    Surface,
    TabDefinition,
    TabGroupDTO,
    TableDTO,
    TextDTO,
    component_registry,
)


def _validate_filter_dto(raw: Any) -> BaseComponentDTO:
    """Validate a raw filter entry against the registered filter component DTOs.

    Args:
        raw: Unvalidated filter component payload or DTO instance.

    Returns:
        Validated filter component DTO.
    """
    return component_registry.validate_component(raw, expect_filter=True)


def _validate_view_dto(raw: Any) -> BaseComponentDTO:
    """Validate a raw view entry against the registered non-filter component DTOs.

    Args:
        raw: Unvalidated view/container component payload or DTO instance.

    Returns:
        Validated view or container component DTO.
    """
    return component_registry.validate_component(raw, expect_filter=False)


DashboardFilter = Annotated[
    SerializeAsAny[BaseComponentDTO],
    BeforeValidator(_validate_filter_dto),
]
DashboardView = Annotated[
    SerializeAsAny[BaseComponentDTO],
    BeforeValidator(_validate_view_dto),
]


class DashboardGrid(BaseModel):
    """Canvas grid settings shared across dashboard pages."""

    columns: Literal[12] = 12


class DashboardMeta(BaseModel):
    """Top-level dashboard metadata (title, theme, and grid configuration)."""

    title: str = "Untitled dashboard"
    theme: Literal["dark", "light"] = "dark"
    grid: DashboardGrid = Field(default_factory=DashboardGrid)


class DashboardPage(BaseModel):
    """Metadata for a single dashboard page in multipage navigation."""

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    order: int = Field(ge=1)


def default_dashboard_pages() -> list[DashboardPage]:
    """Return the default single-page list used when ``pages`` is omitted.

    Returns:
        List containing the default main page definition.
    """
    return [DashboardPage(id=DEFAULT_PAGE_ID, title="Главная", order=1)]


class DataSource(BaseModel):
    """Schema description of a dataset bound to the dashboard."""

    model_config = ConfigDict(populate_by_name=True)

    type: Literal["backend_dataset"] = "backend_dataset"
    dataset_id: str | None = Field(default=None, alias="datasetId")
    name: str = "data.csv"
    format: str | None = None
    delimiter: str | None = None
    encoding: str | None = None
    sheet_name: str | None = Field(default=None, alias="sheetName")
    fields: list[str] = Field(default_factory=list)


# Main dashboard schema dto
class DashboardSchema(BaseModel):
    """Root Dashboard Schema v2 model validated by backend APIs and renderers."""

    model_config = ConfigDict(populate_by_name=True)

    version: Literal[1, 2] = 2
    dashboard: DashboardMeta
    pages: list[DashboardPage] = Field(
        default_factory=default_dashboard_pages,
        min_length=1,
    )
    data_sources: list[DataSource] = Field(alias="dataSources", min_length=1)
    filters: list[DashboardFilter] = Field(default_factory=list)
    views: list[DashboardView] = Field(default_factory=list)

    @field_validator("pages")
    @classmethod
    def page_ids_must_be_unique(
        cls,
        pages: list[DashboardPage],
    ) -> list[DashboardPage]:
        """Ensure every dashboard page has a unique identifier.

        Args:
            pages: List of page definitions on the dashboard.

        Returns:
            The validated page list when all page IDs are unique.
        """
        ids = [page.id for page in pages]
        if len(ids) != len(set(ids)):
            raise ValueError("Page ids must be unique")
        return pages

    @model_validator(mode="after")
    def validate_dashboard_components(self) -> Self:
        """Run cross-component invariants across pages, IDs, containers, and links.

        Returns:
            The validated ``DashboardSchema`` instance.
        """
        page_ids = {page.id for page in self.pages}
        components = [*self.filters, *self.views]
        all_ids = [component.id for component in components]

        # Check if all component ids in filters and views are unique
        if len(all_ids) != len(set(all_ids)):
            raise ValueError("Component ids must be unique across dashboard")

        groups = {
            component.id: component
            for component in components
            if issubclass(
                component_registry.resolve(component.type), BaseContainerComponent
            )
        }
        for component in components:
            if component.page_id not in page_ids:
                raise ValueError(f'Component page "{component.page_id}" does not exist')
            component_cls = component_registry.resolve(component.type)
            component_cls.validate_in_dashboard(
                component,
                page_ids=page_ids,
                groups=groups,
            )
        return self


class DashboardSchemaPayload(BaseModel):
    """Request wrapper carrying a dashboard schema under the ``schema`` key."""

    model_config = ConfigDict(populate_by_name=True)

    # Alias avoids shadowing deprecated BaseModel.schema() in Pydantic v2.
    dashboard_schema: DashboardSchema = Field(alias="schema")


def validate_dashboard_schema(
    schema: DashboardSchema | dict[str, Any],
) -> dict[str, Any]:
    """Validate and normalize a dashboard schema into a camelCase dictionary.

    Args:
        schema: Already-validated ``DashboardSchema`` or raw schema dict.

    Returns:
        Normalized schema dict serialized with camelCase field aliases.
    """
    if isinstance(schema, DashboardSchema):
        return schema.model_dump(by_alias=True)
    return DashboardSchema.model_validate(schema).model_dump(by_alias=True)


__all__ = [
    "DEFAULT_PAGE_ID",
    "Aggregation",
    "AreaChartDTO",
    "BarChartDTO",
    "BaseChartDTO",
    "BaseComponentDTO",
    "DashboardFilter",
    "DashboardGrid",
    "DashboardMeta",
    "DashboardPage",
    "DashboardSchema",
    "DashboardSchemaPayload",
    "DashboardView",
    "DataControlFilterDTO",
    "DataSource",
    "FilterWidget",
    "LayoutDTO",
    "LayoutGroupDTO",
    "LineChartDTO",
    "MetricDTO",
    "PageLinkDTO",
    "ProgressDTO",
    "ScatterPlotDTO",
    "SelectboxFilterDTO",
    "SortOrder",
    "Surface",
    "TabDefinition",
    "TabGroupDTO",
    "TableDTO",
    "TextDTO",
    "default_dashboard_pages",
    "validate_dashboard_schema",
]
