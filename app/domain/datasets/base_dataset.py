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
    export_requirements: ClassVar[tuple[str, ...]] = ()

    def __init__(self, **options: Any) -> None:
        self.options: dict[str, Any] = options

    @classmethod
    def from_config(
        cls,
        config: dict[str, Any] | None = None,
        *,
        path: Path | str | None = None,
    ) -> Self:
        return cls(**(config or {}))

    def detect_options(self) -> dict[str, Any]:
        """Auto-detect source-specific options (e.g. delimiter, encoding, sheet) to store in meta.json."""
        return {}

    @abstractmethod
    def read_dataframe(self, nrows: int | None = None) -> pd.DataFrame:
        """Load dataset contents as a pandas DataFrame."""

    @staticmethod
    def _schema_from_dataframe(
        sample_df: pd.DataFrame,
    ) -> tuple[list[str], dict[str, str]]:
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
        """Read a sample and infer column names and semantic field types."""
        sample_df = self.read_dataframe(nrows=sample_rows)
        return self._schema_from_dataframe(sample_df)

    def inspect(
        self,
        sample_rows: int = 100,
    ) -> tuple[dict[str, Any], list[str], dict[str, str]]:
        """Detect options and infer schema in one pass on dataset upload."""
        options = self.detect_options()
        fields, field_types = self.extract_schema(sample_rows=sample_rows)
        return options, fields, field_types

    @classmethod
    def build_export_source(cls, source: dict[str, Any]) -> dict[str, Any]:
        """Return JSON-serializable source metadata embedded into exported app.py.

        Override in non-file sources (e.g. SQL) to strip credentials before export.
        """
        return {
            "datasetId": source.get("datasetId") or "default",
            "name": source.get("name") or "data.csv",
            "format": source.get("format") or cls.format_name,
        }

    @classmethod
    @abstractmethod
    def export_loader_lines(cls) -> list[str]:
        """Return body lines for loading this format inside exported app.py.

        Variables available in scope: `source` (dict) and `data_dir` (Path).
        """


class FileDataset(BaseDataset):
    """Base class for datasets stored as physical files on disk."""

    is_file_based: ClassVar[bool] = True

    def __init__(self, path: Path | str, **options: Any) -> None:
        super().__init__(**options)
        self.path = Path(path)

    @classmethod
    def from_config(
        cls,
        config: dict[str, Any] | None = None,
        *,
        path: Path | str | None = None,
    ) -> Self:
        if path is None:
            raise ValueError(f"Dataset format '{cls.format_name}' requires a file path")
        return cls(path=path, **(config or {}))
