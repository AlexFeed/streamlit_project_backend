from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, ClassVar, Self

import pandas as pd
from pandas.api.types import (
    is_bool_dtype,
    is_datetime64_any_dtype,
    is_numeric_dtype,
)


def infer_field_type(series: Any) -> str:
    """Infer the semantic dashboard field type for a pandas Series.

    Args:
        series: Column values to inspect (typically a pandas Series).

    Returns:
        Semantic field type string: ``"boolean"``, ``"number"``, ``"datetime"``, or ``"string"``.
    """
    if is_bool_dtype(series):
        return "boolean"
    if is_numeric_dtype(series):
        return "number"
    if is_datetime64_any_dtype(series):
        return "datetime"

    non_empty = series.dropna()
    if not non_empty.empty:
        parsed_dates = pd.to_datetime(
            non_empty,
            errors="coerce",
            format="mixed",
        )
        if parsed_dates.notna().mean() >= 0.9:
            return "datetime"

    return "string"


class BaseDataset(ABC):
    """Base contract for any tabular dataset source (files, SQL queries, APIs)."""

    format_name: ClassVar[str]
    extensions: ClassVar[tuple[str, ...]] = ()
    is_file_based: ClassVar[bool] = False
    export_as_csv_snapshot: ClassVar[bool] = False
    export_requirements: ClassVar[tuple[str, ...]] = ()

    def __init__(self, **options: Any) -> None:
        """Initialize the dataset with source-specific configuration options.

        Args:
            **options: Arbitrary format-specific options preserved on the instance.

        Returns:
            None.
        """
        self.options: dict[str, Any] = options

    @classmethod
    def from_config(
        cls,
        config: dict[str, Any] | None = None,
        *,
        path: Path | str | None = None,
    ) -> Self:
        """Instantiate the dataset class from stored metadata and optional path.

        Args:
            config: Source metadata or option dictionary (e.g. from ``meta.json``).
            path: Optional filesystem path; unused by non-file dataset implementations.

        Returns:
            Initialized dataset instance of ``cls``.
        """
        return cls(**(config or {}))

    def detect_options(self) -> dict[str, Any]:
        """Auto-detect source-specific options (e.g. delimiter, encoding, sheet) to store in meta.json.

        Returns:
            Dictionary of detected options to persist in dataset metadata.
        """
        return {}

    @abstractmethod
    def read_dataframe(self, nrows: int | None = None) -> pd.DataFrame:
        """Load dataset contents as a pandas DataFrame.

        Args:
            nrows: Optional maximum number of rows to read; ``None`` loads the full dataset.

        Returns:
            Loaded tabular data as a pandas DataFrame.
        """

    @staticmethod
    def _schema_from_dataframe(
        sample_df: pd.DataFrame,
    ) -> tuple[list[str], dict[str, str]]:
        """Extract column names and inferred semantic field types from a sample DataFrame.

        Args:
            sample_df: Sample DataFrame whose columns should be inspected.

        Returns:
            Tuple ``(fields, field_types)`` with ordered column names and a mapping of column name to type.
        """
        fields = [str(col) for col in sample_df.columns]
        field_types = {
            str(field): infer_field_type(sample_df[field])
            for field in sample_df.columns
        }
        return fields, field_types

    def extract_schema(
        self,
        sample_rows: int = 100,
    ) -> tuple[list[str], dict[str, str]]:
        """Read a sample and infer column names and semantic field types.

        Args:
            sample_rows: Maximum number of rows to read for type inference.

        Returns:
            Tuple ``(fields, field_types)`` with ordered column names and inferred field types.
        """
        sample_df = self.read_dataframe(nrows=sample_rows)
        return self._schema_from_dataframe(sample_df)

    def inspect(
        self,
        sample_rows: int = 100,
    ) -> tuple[dict[str, Any], list[str], dict[str, str]]:
        """Detect options and infer schema in one pass on dataset upload.

        Args:
            sample_rows: Maximum number of rows to read for schema inference.

        Returns:
            Tuple ``(options, fields, field_types)`` containing detected options, column names, and field types.
        """
        options = self.detect_options()
        fields, field_types = self.extract_schema(sample_rows=sample_rows)
        return options, fields, field_types

    @classmethod
    def build_export_source(cls, source: dict[str, Any]) -> dict[str, Any]:
        """Return JSON-serializable source metadata embedded into exported app.py.

        Override in non-file sources (e.g. SQL) to strip credentials before export.

        Args:
            source: Raw data source dictionary from the dashboard schema or dataset metadata.

        Returns:
            Sanitized, JSON-serializable source metadata dict for export/preview templates.
        """
        return {
            "datasetId": source.get("datasetId") or "default",
            "name": source.get("name") or "data.csv",
            "format": (
                "csv"
                if cls.export_as_csv_snapshot
                else (source.get("format") or cls.format_name)
            ),
        }

    @classmethod
    @abstractmethod
    def export_direct_loader_lines(
        cls,
        source: dict[str, Any],
        data_dir_var: str = "DATA_DIR",
    ) -> list[str]:
        """Return readable body lines for a dedicated cached loader function in ``app.py``.

        Subclasses implement this to emit direct ``pd.read_csv`` / ``pd.read_excel`` calls.

        Args:
            source: Sanitized export data source metadata dictionary.
            data_dir_var: Name of the ``Path`` variable pointing to the exported ``data/`` directory.

        Returns:
            List of Python statement lines for the generated loader function body.
        """


class FileDataset(BaseDataset):
    """Base class for datasets stored as physical files on disk."""

    is_file_based: ClassVar[bool] = True

    def __init__(self, path: Path | str, **options: Any) -> None:
        """Initialize a file-backed dataset with its on-disk path.

        Args:
            path: Path to the dataset file on disk.
            **options: Additional format-specific options forwarded to ``BaseDataset``.

        Returns:
            None.
        """
        super().__init__(**options)
        self.path = Path(path)

    @classmethod
    def from_config(
        cls,
        config: dict[str, Any] | None = None,
        *,
        path: Path | str | None = None,
    ) -> Self:
        """Instantiate a file-backed dataset from metadata and a required file path.

        Args:
            config: Optional metadata or format options dictionary.
            path: Required filesystem path to the stored data file.

        Returns:
            Initialized file-backed dataset instance of ``cls``.
        """
        if path is None:
            raise ValueError(f"Dataset format '{cls.format_name}' requires a file path")
        return cls(path=path, **(config or {}))
