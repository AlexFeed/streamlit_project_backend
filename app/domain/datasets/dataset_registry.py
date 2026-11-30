from pathlib import Path
from typing import Any

from app.domain.datasets.base_dataset import BaseDataset
from app.domain.datasets.delimited_dataset import CsvDataset, TsvDataset
from app.domain.datasets.excel_dataset import ExcelDataset
from app.domain.datasets.sql_dataset import SQLDataset


class DatasetRegistry:
    """Registry mapping format names and file extensions to BaseDataset subclasses."""

    def __init__(self, default_cls: type[BaseDataset] = CsvDataset) -> None:
        """Initialize an empty dataset registry with a fallback handler class.

        Args:
            default_cls: Dataset class returned when neither format name nor extension matches.

        Returns:
            None.
        """
        self._by_format: dict[str, type[BaseDataset]] = {}
        self._by_extension: dict[str, type[BaseDataset]] = {}
        self._default_cls = default_cls

    def register(self, dataset_cls: type[BaseDataset]) -> type[BaseDataset]:
        """Register a dataset handler class by its format name and file extensions.

        Args:
            dataset_cls: ``BaseDataset`` subclass declaring a non-empty ``format_name``.

        Returns:
            The registered ``dataset_cls`` (allows decorator-style usage).
        """
        format_key = dataset_cls.format_name.strip().lower()
        if not format_key:
            raise ValueError("Dataset class must define a non-empty format_name")

        self._by_format[format_key] = dataset_cls
        for ext in dataset_cls.extensions:
            normalized_ext = ext.lower() if ext.startswith(".") else f".{ext.lower()}"
            self._by_extension[normalized_ext] = dataset_cls
        return dataset_cls

    def resolve(
        self,
        *,
        format_name: str | None = None,
        filename: str | Path | None = None,
    ) -> type[BaseDataset]:
        """Resolve a dataset handler class by explicit format name or filename extension.

        Args:
            format_name: Optional explicit format identifier (e.g. ``"csv"``, ``"excel"``, ``"sql"``).
            filename: Optional filename or path used to match by extension when ``format_name`` is omitted.

        Returns:
            Matching ``BaseDataset`` subclass, or ``self._default_cls`` if no match is found.
        """
        if format_name and format_name.strip():
            matched = self._by_format.get(format_name.strip().lower())
            if matched is None:
                raise ValueError(f"Unsupported dataset format: {format_name}")
            return matched

        if filename is not None:
            ext = Path(filename).suffix.lower()
            matched = self._by_extension.get(ext)
            if matched is not None:
                return matched

        return self._default_cls

    def open(
        self,
        *,
        path: Path | str | None = None,
        meta: dict[str, Any] | None = None,
        format_name: str | None = None,
        **options: Any,
    ) -> BaseDataset:
        """Resolve the appropriate dataset handler and instantiate it from metadata/options.

        Args:
            path: Optional filesystem path for file-backed datasets.
            meta: Optional stored dataset metadata dictionary (e.g. from ``meta.json``).
            format_name: Optional explicit format override taking precedence over ``meta["format"]``.
            **options: Extra options merged on top of ``meta`` before instantiation.

        Returns:
            Initialized ``BaseDataset`` instance ready for reading or inspection.
        """
        config = {**(meta or {}), **options}
        resolved_format = format_name or config.get("format")
        filename = path if path is not None else config.get("name")
        dataset_cls = self.resolve(format_name=resolved_format, filename=filename)
        return dataset_cls.from_config(config, path=path)

    def collect_export_requirements(
        self,
        sources: list[dict[str, Any]],
    ) -> list[str]:
        """Collect unique pip package requirements needed by the given exported data sources.

        Args:
            sources: List of exported data source metadata dicts from a dashboard schema.

        Returns:
            Deduplicated list of pip requirement specifiers in encounter order.
        """
        requirements: list[str] = []
        for source in sources:
            dataset_cls = self.resolve(
                format_name=source.get("format"),
                filename=source.get("name"),
            )
            for req in dataset_cls.export_requirements:
                if req not in requirements:
                    requirements.append(req)
        return requirements


dataset_registry = DatasetRegistry()
dataset_registry.register(CsvDataset)
dataset_registry.register(TsvDataset)
dataset_registry.register(ExcelDataset)
dataset_registry.register(SQLDataset)
