from typing import Any, ClassVar

import pandas as pd

from app.domain.datasets.base_dataset import BaseDataset


class SQLDataset(BaseDataset):
    """Dataset adapter for reading a table from a saved SQLAlchemy connection."""

    format_name: ClassVar[str] = "sql"
    export_as_csv_snapshot: ClassVar[bool] = True

    def __init__(
        self,
        table: str,
        user_id: str | None = None,
        connection_id: str | None = None,
        schema: str | None = None,
        *,
        userId: str | None = None,
        connectionId: str | None = None,
        **options: Any,
    ) -> None:
        """Initialize a SQL-backed dataset referencing a saved user connection and table.

        Args:
            table: Target SQL table name to read.
            user_id: Owner user identifier in snake_case.
            connection_id: Saved SQL connection identifier in snake_case.
            schema: Optional database schema name (omitted for SQLite).
            userId: CamelCase alias for ``user_id`` (used by ``meta.json``).
            connectionId: CamelCase alias for ``connection_id`` (used by ``meta.json``).
            **options: Additional metadata options forwarded to ``BaseDataset``.

        Returns:
            None.
        """
        super().__init__(**options)
        resolved_user_id = user_id or userId
        resolved_connection_id = connection_id or connectionId
        if not resolved_user_id or not resolved_connection_id:
            raise ValueError("SQLDataset requires 'user_id' and 'connection_id'")
        self.user_id = resolved_user_id
        self.connection_id = resolved_connection_id
        self.table = table
        self.schema = schema

    def read_dataframe(self, nrows: int | None = None) -> pd.DataFrame:
        """Read rows from the configured SQL table through the SQL connection service.

        Args:
            nrows: Optional maximum number of rows to fetch; ``None`` reads the full table up to the server row limit.

        Returns:
            Loaded table rows as a pandas DataFrame.
        """
        # Lazy import keeps app.domain decoupled from app.services at import time
        from app.services.sql_connection_service import read_connection_table

        return read_connection_table(
            user_id=self.user_id,
            connection_id=self.connection_id,
            schema=self.schema,
            table_name=self.table,
            limit=nrows,
        )

    @classmethod
    def export_direct_loader_lines(
        cls,
        source: dict[str, Any],
        data_dir_var: str = "DATA_DIR",
    ) -> list[str]:
        """Guard against generating direct code for an un-snapshotted SQL source.

        Args:
            source: Unused; SQL sources must be snapshotted to CSV before code generation.
            data_dir_var: Unused data directory variable name.

        Returns:
            List with a single ``raise ValueError(...)`` statement line.
        """
        del source, data_dir_var
        return ["raise ValueError('SQL sources must be snapshotted before export')"]
