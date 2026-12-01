from typing import Any

from app.domain.streamlit_components.base_component import BaseComponent
from app.domain.streamlit_components.base_dto import BaseComponentDTO
from app.domain.streamlit_components.charts import (
    AreaChartComponent,
    BarChartComponent,
    LineChartComponent,
    ScatterPlotComponent,
)
from app.domain.streamlit_components.containers import (
    LayoutGroupComponent,
    TabGroupComponent,
)
from app.domain.streamlit_components.filters import (
    BaseFilterComponent,
    DataControlFilterComponent,
    SelectboxFilterComponent,
)
from app.domain.streamlit_components.widgets import (
    MetricComponent,
    PageLinkComponent,
    ProgressComponent,
    TableComponent,
    TextComponent,
)


class ComponentRegistry:
    """Registry mapping component ``type`` names to ``BaseComponent`` subclasses.

    Fields:
        _by_type: Internal dict of ``normalized_type -> component_cls``.
    """

    def __init__(self) -> None:
        """Initialize an empty component registry."""
        self._by_type: dict[str, type[BaseComponent[Any]]] = {}

    def register(
        self, component_cls: type[BaseComponent[Any]]
    ) -> type[BaseComponent[Any]]:
        """Register a component class under its ``component_type`` name.

        Args:
            component_cls: ``BaseComponent`` subclass with a non-empty ``component_type``.

        Returns:
            The registered ``component_cls``.
        """
        key = component_cls.component_type.strip().lower()
        if not key:
            raise ValueError("Component class must define a non-empty component_type")
        self._by_type[key] = component_cls
        return component_cls

    def unregister(self, component_type: str) -> None:
        """Remove a component type from the registry if present.

        Args:
            component_type: Schema component type name to remove.
        """
        self._by_type.pop(component_type.strip().lower(), None)

    def has(self, component_type: str | None) -> bool:
        """Return ``True`` if ``component_type`` is registered.

        Args:
            component_type: Schema component type name to check.

        Returns:
            ``True`` when the type exists in the registry.
        """
        return bool(component_type and component_type.strip().lower() in self._by_type)

    def resolve(self, component_type: str | None) -> type[BaseComponent[Any]]:
        """Look up the ``BaseComponent`` subclass for ``component_type`` or raise ``ValueError``.

        Args:
            component_type: Schema component type name.

        Returns:
            Registered ``BaseComponent`` subclass.
        """
        if not component_type or not str(component_type).strip():
            raise ValueError("Component type is required")
        matched = self._by_type.get(str(component_type).strip().lower())
        if matched is None:
            raise ValueError(f"Unsupported component type: {component_type}")
        return matched

    def create(self, config: BaseComponentDTO | dict[str, Any]) -> BaseComponent[Any]:
        """Resolve and instantiate the component class for a schema config dict or DTO.

        Args:
            config: Component config dictionary or already-validated DTO containing ``type``.

        Returns:
            Concrete ``BaseComponent`` instance.
        """
        # Accepts either a raw schema dict (validated in BaseComponent.__init__) or a pre-validated DTO.
        comp_type = (
            config.type if isinstance(config, BaseComponentDTO) else config.get("type")
        )
        return self.resolve(comp_type)(config)

    def validate_component(
        self,
        raw: Any,
        *,
        expect_filter: bool | None = None,
    ) -> BaseComponentDTO:
        """Validate a raw component dict or DTO using its registered Pydantic DTO.

        Args:
            raw: Raw component dict or ``BaseComponentDTO`` instance.
            expect_filter: Optional guard (``True`` for filters, ``False`` for views).

        Returns:
            Validated concrete ``BaseComponentDTO`` subclass instance.
        """
        if isinstance(raw, BaseComponentDTO):
            cls = self.resolve(raw.type)
            self._check_bucket(cls, expect_filter=expect_filter)
            if isinstance(raw, cls.dto_model):
                return raw
            return cls.dto_model.model_validate(raw.model_dump(by_alias=True))

        if not isinstance(raw, dict):
            raise ValueError("Component entry must be an object")

        cls = self.resolve(raw.get("type"))
        self._check_bucket(cls, expect_filter=expect_filter)
        return cls.dto_model.model_validate(raw)

    @staticmethod
    def _check_bucket(
        component_cls: type[BaseComponent[Any]],
        *,
        expect_filter: bool | None,
    ) -> None:
        """Verify that a component belongs to the expected schema bucket (filters vs views).

        Args:
            component_cls: Resolved ``BaseComponent`` subclass.
            expect_filter: ``True`` for ``filters``, ``False`` for ``views``, ``None`` to skip.
        """
        # Filter vs view bucket membership is defined by inheriting from BaseFilterComponent.
        is_filter = issubclass(component_cls, BaseFilterComponent)
        if expect_filter is True and not is_filter:
            raise ValueError(
                f"Component type '{component_cls.component_type}' is not a filter"
            )
        if expect_filter is False and is_filter:
            raise ValueError(
                f"Component type '{component_cls.component_type}' must be placed in filters"
            )

    def list_types(self) -> list[str]:
        """Return all registered component type names in registration order.

        Returns:
            List of normalized component type names.
        """
        return list(self._by_type.keys())

    def collect_export_requirements(self, schema: dict[str, Any]) -> list[str]:
        """Collect unique extra pip requirements declared by components in ``schema``.

        Args:
            schema: Validated dashboard schema dictionary.

        Returns:
            Ordered list of unique pip requirement specifiers.
        """
        requirements: list[str] = []
        for raw in [*(schema.get("filters") or []), *(schema.get("views") or [])]:
            comp_type = raw.get("type") if isinstance(raw, dict) else None
            if not self.has(comp_type):
                continue
            # Custom plugins may declare optional pip packages via an `export_requirements` tuple.
            for req in getattr(self.resolve(comp_type), "export_requirements", ()):
                if req not in requirements:
                    requirements.append(req)
        return requirements


component_registry = ComponentRegistry()
for _builtin in (
    SelectboxFilterComponent,
    DataControlFilterComponent,
    LineChartComponent,
    BarChartComponent,
    AreaChartComponent,
    ScatterPlotComponent,
    MetricComponent,
    ProgressComponent,
    TableComponent,
    TextComponent,
    PageLinkComponent,
    LayoutGroupComponent,
    TabGroupComponent,
):
    component_registry.register(_builtin)
