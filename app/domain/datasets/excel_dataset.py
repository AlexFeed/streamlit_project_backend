from pathlib import Path
from typing import Any, BinaryIO, ClassVar

import pandas as pd

from app.domain.datasets.base_dataset import FileDataset


class ExcelDataset(FileDataset):
    """Excel workbook dataset (.xlsx, .xls)."""

    format_name: ClassVar[str] = "excel"
    extensions: ClassVar[tuple[str, ...]] = (".xlsx", ".xls")
    export_requirements: ClassVar[tuple[str, ...]] = ("openpyxl>=3.1",)

    def __init__(
        self,
        path: Path | str,
        sheet_name: str | None = None,
        sheetName: str | None = None,
        **options: Any,
    ) -> None:
        """Initialize an Excel dataset with an optional target worksheet name.

        Args:
            path: Path to the Excel workbook file on disk.
            sheet_name: Preferred worksheet name in snake_case.
            sheetName: CamelCase alias for worksheet name (used by ``meta.json``).
            **options: Additional options forwarded to ``FileDataset``.

        Returns:
            None.
        """
        super().__init__(path=path, **options)
        self.sheet_name = sheet_name if sheet_name is not None else sheetName

    def _resolve_sheet_name(self, available_sheets: list[Any]) -> str:
        """Resolve and store a valid worksheet name, falling back to the first sheet.

        Args:
            available_sheets: Sheet names reported by ``pandas.ExcelFile``.

        Returns:
            Selected worksheet name guaranteed to exist in ``available_sheets``.
        """
        if not available_sheets:
            raise ValueError("Excel workbook contains no sheets")
        if not self.sheet_name or self.sheet_name not in available_sheets:
            self.sheet_name = str(available_sheets[0])
        return self.sheet_name

    def detect_options(self) -> dict[str, Any]:
        """Inspect the workbook and resolve the active worksheet name to persist.

        Returns:
            Dictionary containing the resolved ``"sheetName"``.
        """
        with pd.ExcelFile(self.path) as excel_file:
            selected_sheet = self._resolve_sheet_name(excel_file.sheet_names)
        return {
            "sheetName": selected_sheet,
        }

    def inspect(
        self,
        sample_rows: int = 100,
    ) -> tuple[dict[str, Any], list[str], dict[str, str]]:
        """Resolve the worksheet and infer schema while opening the Excel workbook only once.

        Args:
            sample_rows: Maximum number of rows to read for schema inference.

        Returns:
            Tuple ``(options, fields, field_types)`` with resolved ``sheetName``, column names, and field types.
        """
        with pd.ExcelFile(self.path) as excel_file:
            selected_sheet = self._resolve_sheet_name(excel_file.sheet_names)
            sample_df = pd.read_excel(
                excel_file,
                sheet_name=selected_sheet,
                nrows=sample_rows,
            )
        fields, field_types = self._schema_from_dataframe(sample_df)
        return {"sheetName": selected_sheet}, fields, field_types

    def read_dataframe(self, nrows: int | None = None) -> pd.DataFrame:
        """Read the selected worksheet into a pandas DataFrame.

        Args:
            nrows: Optional maximum number of rows to read; ``None`` reads the entire sheet.

        Returns:
            Loaded pandas DataFrame from the resolved worksheet (or the first sheet as fallback).
        """
        with pd.ExcelFile(self.path) as excel_file:
            target_sheet: str | int = (
                self.sheet_name
                if isinstance(self.sheet_name, str)
                and self.sheet_name in excel_file.sheet_names
                else 0
            )
            return pd.read_excel(excel_file, sheet_name=target_sheet, nrows=nrows)

    @classmethod
    def build_export_source(cls, source: dict[str, Any]) -> dict[str, Any]:
        """Build export metadata including the target Excel worksheet name.

        Args:
            source: Raw data source metadata dictionary.

        Returns:
            Export source metadata dict with ``"sheetName"`` added.
        """
        return {
            **super().build_export_source(source),
            "sheetName": source.get("sheetName"),
        }

    @classmethod
    def export_direct_loader_lines(
        cls,
        source: dict[str, Any],
        data_dir_var: str = "DATA_DIR",
    ) -> list[str]:
        """Return direct ``pd.read_excel`` lines for a standalone cached loader in ``app.py``.

        Args:
            source: Sanitized export data source metadata (name and optional ``sheetName``).
            data_dir_var: Name of the ``Path`` variable pointing to the exported ``data/`` directory.

        Returns:
            List of Python statement lines that resolve the workbook path and call ``pd.read_excel``.
        """
        filename = source.get("name") or "data.xlsx"
        sheet = source.get("sheetName") or 0
        return [
            f"path = {data_dir_var} / {filename!r}",
            "if not path.exists():",
            "    raise FileNotFoundError(f'Data file not found: {path}')",
            f"return pd.read_excel(path, sheet_name={sheet!r})",
        ]

    @classmethod
    def inspect_sheets(
        cls,
        file_obj: BinaryIO,
        filename: str | None = None,
    ) -> list[str]:
        """List worksheet names from an uploaded Excel file stream without saving it to disk.

        Args:
            file_obj: Binary file-like object positioned at the workbook contents.
            filename: Original uploaded filename used to validate the Excel extension.

        Returns:
            List of worksheet names present in the workbook.
        """
        ext = Path(filename or "").suffix.lower()
        if ext not in cls.extensions:
            raise ValueError("File is not an Excel workbook (.xlsx, .xls)")
        try:
            excel = pd.ExcelFile(file_obj)
            sheets = excel.sheet_names
            file_obj.seek(0)  # Reset file pointer to the beginning
            return [str(sheet) for sheet in sheets]
        except Exception as error:
            raise ValueError(f"Failed to read Excel structure: {error}") from error
