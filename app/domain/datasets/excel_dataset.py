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
        super().__init__(path=path, **options)
        self.sheet_name = sheet_name if sheet_name is not None else sheetName

    def _resolve_sheet_name(self, available_sheets: list[Any]) -> str:
        if not available_sheets:
            raise ValueError("Excel workbook contains no sheets")
        if not self.sheet_name or self.sheet_name not in available_sheets:
            self.sheet_name = str(available_sheets[0])
        return self.sheet_name

    def detect_options(self) -> dict[str, Any]:
        with pd.ExcelFile(self.path) as excel_file:
            selected_sheet = self._resolve_sheet_name(excel_file.sheet_names)
        return {
            "sheetName": selected_sheet,
        }

    def inspect(
        self,
        sample_rows: int = 100,
    ) -> tuple[dict[str, Any], list[str], dict[str, str]]:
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
        return {
            **super().build_export_source(source),
            "sheetName": source.get("sheetName"),
        }

    @classmethod
    def export_loader_lines(cls) -> list[str]:
        return [
            "path = data_dir / source['name']",
            "if not path.exists():",
            "    raise FileNotFoundError(f'Data file not found: {path}')",
            "return pd.read_excel(path, sheet_name=source.get('sheetName') or 0)",
        ]

    @classmethod
    def inspect_sheets(
        cls,
        file_obj: BinaryIO,
        filename: str | None = None,
    ) -> list[str]:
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
