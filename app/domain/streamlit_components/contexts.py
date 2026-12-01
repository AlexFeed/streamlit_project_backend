from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.domain.streamlit_components.base_component import BaseComponent
    from app.domain.streamlit_components.registry import ComponentRegistry


def _resolve_dataset_id(
    dataset_id: str | None,
    datasets: dict[str, Any],
) -> str | None:
    """Resolve ``dataset_id`` against ``datasets`` or fall back to the first key.

    Args:
        dataset_id: Explicit dataset ID from a component config, or ``None``.
        datasets: Mapping keyed by ``datasetId``.

    Returns:
        Matched dataset ID string, or ``None`` if ``datasets`` is empty.
    """
    if dataset_id and dataset_id in datasets:
        return str(dataset_id)
    first = next(iter(datasets), None)
    return str(first) if first is not None else None


@dataclass
class PreviewContext:
    """Runtime context passed to components during live Streamlit preview.

    Fields:
        schema: Validated dashboard schema dict.
        datasets, filtered_datasets: Full and filtered DataFrames by ``datasetId``.
        source_df, filtered_df: DataFrames resolved for the current component.
        container_height, content_height: Outer and inner pixel heights.
        navigation_pages: Map of ``pageId -> st.Page`` for page links.
        grouped: ``True`` when rendered inside a layout group or tab group.
        registry: Active ``ComponentRegistry`` for resolving nested children.
        render_card: Card wrapper callback injected by ``layout_engine`` for child rendering.
    """

    schema: dict[str, Any]
    datasets: dict[str, Any]
    filtered_datasets: dict[str, Any]
    source_df: Any = None
    filtered_df: Any = None
    container_height: int | None = None
    content_height: int = 320
    navigation_pages: dict[str, Any] = field(default_factory=dict)
    grouped: bool = False
    registry: ComponentRegistry | None = None
    render_card: Callable[[BaseComponent[Any], PreviewContext], None] | None = None

    def render_child(
        self,
        child: BaseComponent[Any],
        *,
        container_height: int | None = None,
        grouped: bool = True,
    ) -> None:
        """Render a component inside a derived child preview context.

        Resolves ``source_df`` and ``filtered_df`` for ``child`` when required and
        delegates outer card wrapping to ``self.render_card``.

        Args:
            child: Instantiated child component to render.
            container_height: Outer pixel height for the child card, or ``None``.
            grouped: ``True`` when rendered inside a layout group or tab group.
        """
        ds_id = (
            _resolve_dataset_id(child.dto.dataset_id, self.datasets)
            if child.requires_dataset
            else None
        )
        child_ctx = PreviewContext(
            schema=self.schema,
            datasets=self.datasets,
            filtered_datasets=self.filtered_datasets,
            source_df=self.datasets[ds_id] if ds_id else None,
            filtered_df=self.filtered_datasets[ds_id] if ds_id else None,
            container_height=container_height,
            navigation_pages=self.navigation_pages,
            grouped=grouped,
            registry=self.registry,
            render_card=self.render_card,
        )
        if self.render_card is not None:
            self.render_card(child, child_ctx)
        else:
            child.render_preview(child_ctx)


@dataclass
class ExportContext:
    """Code-generation context shared across components when exporting ``app.py``.

    Fields:
        schema: Validated dashboard schema dict.
        dataset_vars, filtered_vars: Maps of ``datasetId -> variable name``.
        page_vars: Map of ``pageId -> st.Page variable name``.
        container_height, content_height: Outer and inner pixel heights.
        grouped: ``True`` when emitted inside a layout group or tab group.
        registry: Active ``ComponentRegistry`` for emitting nested children.
        helpers: Mutable set tracking tree-shaken helper names used in ``app.py``.
        chart_types: Mutable set tracking Vega-Lite chart types used in ``app.py``.
        generate_card: Card wrapper callback injected by ``layout_engine`` for child codegen.
    """

    schema: dict[str, Any]
    dataset_vars: dict[str, str]
    filtered_vars: dict[str, str]
    page_vars: dict[str, str] = field(default_factory=dict)
    container_height: int | None = None
    content_height: int = 320
    grouped: bool = False
    registry: ComponentRegistry | None = None
    helpers: set[str] = field(default_factory=set)
    chart_types: set[str] = field(default_factory=set)
    generate_card: Callable[[BaseComponent[Any], ExportContext], list[str]] | None = (
        None
    )

    def _resolve_id(self, dataset_id: str | None) -> str | None:
        """Resolve ``dataset_id`` or fall back to the first declared dataset.

        Args:
            dataset_id: Explicit dataset ID from a component config, or ``None``.

        Returns:
            Matched dataset ID, or ``None`` if no datasets exist.
        """
        return _resolve_dataset_id(dataset_id, self.dataset_vars)

    def source_var(self, dataset_id: str | None) -> str | None:
        """Return the Python variable name for the unfiltered dataset.

        Args:
            dataset_id: Explicit dataset ID from a component config, or ``None``.

        Returns:
            Variable name (e.g. ``"df_sales"``), or ``None`` if unavailable.
        """
        ds_id = self._resolve_id(dataset_id)
        return self.dataset_vars.get(ds_id) if ds_id else None

    def filtered_var(self, dataset_id: str | None) -> str | None:
        """Return the Python variable name for the filtered dataset.

        Args:
            dataset_id: Explicit dataset ID from a component config, or ``None``.

        Returns:
            Filtered variable name (falling back to the source variable), or ``None``.
        """
        ds_id = self._resolve_id(dataset_id)
        if not ds_id:
            return None
        return self.filtered_vars.get(ds_id, self.dataset_vars.get(ds_id))

    def generate_child(
        self,
        child: BaseComponent[Any],
        *,
        container_height: int | None = None,
        grouped: bool = True,
    ) -> list[str]:
        """Generate card-wrapped Python lines for ``child`` using a derived export context.

        Args:
            child: Instantiated child component to emit.
            container_height: Outer pixel height for the child card, or ``None``.
            grouped: ``True`` when emitted inside a layout group or tab group.

        Returns:
            List of unindented Python statement lines for the child component.
        """
        child_ctx = ExportContext(
            schema=self.schema,
            dataset_vars=self.dataset_vars,
            filtered_vars=self.filtered_vars,
            page_vars=self.page_vars,
            container_height=container_height,
            grouped=grouped,
            registry=self.registry,
            helpers=self.helpers,
            chart_types=self.chart_types,
            generate_card=self.generate_card,
        )
        if self.generate_card is not None:
            return self.generate_card(child, child_ctx)
        return child.generate_code(child_ctx)
