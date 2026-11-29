from pathlib import Path
from typing import Any, ClassVar, Self

import pandas as pd

from app.domain.datasets.base_dataset import BaseDataset
from app.services.sql_connection_service import read_connection_table


class SQLDataset(BaseDataset):
    format_name: ClassVar[str] = "sql"

    def __init__(
        self,
        user_id: str,
        connection_id: str,
        table: str,
        schema: str | None = None,
        **options: Any,
    ) -> None:
        super().__init__(**options)
        self.user_id = user_id
        self.connection_id = connection_id
        self.table = table
        self.schema = schema

    @classmethod
    def from_config(
        cls,
        config: dict[str, Any] | None = None,
        *,
        path: Path | str | None = None,
    ) -> Self:
        del path
        return cls(**(config or {}))

    def read_dataframe(self, nrows: int | None = None) -> pd.DataFrame:
        return read_connection_table(
            user_id=self.user_id,
            connection_id=self.connection_id,
            schema=self.schema,
            table_name=self.table,
            limit=nrows,
        )

    @classmethod
    def build_export_source(cls, source: dict[str, Any]) -> dict[str, Any]:
        return {
            "datasetId": source.get("datasetId") or "default",
            "name": source.get("name") or "data.csv",
            "format": "csv",
        }

    @classmethod
    def export_loader_lines(cls) -> list[str]:
        return ["raise ValueError('SQL sources must be snapshotted before export')"]
