import os
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import ProgrammingError, SQLAlchemyError

from app.api.datasets_routes import router as datasets_router
from app.services import auth_service, dataset_service, sql_connection_service
from app.services.generator_service import build_dashboard_zip
from app.services.preview_service import PreviewService


def _sqlite_database_bytes() -> bytes:
    with tempfile.TemporaryDirectory() as directory:
        database_path = Path(directory) / "source.sqlite"
        connection = sqlite3.connect(database_path)
        connection.execute("CREATE TABLE sales (region TEXT, sales INTEGER)")
        connection.executemany(
            "INSERT INTO sales VALUES (?, ?)",
            [("North", 10), ("South", 20)],
        )
        connection.commit()
        connection.close()
        return database_path.read_bytes()


def _export_schema(dataset: dict) -> dict:
    return {
        "version": 2,
        "dashboard": {
            "title": "SQL export",
            "grid": {"columns": 12},
        },
        "dataSources": [
            {
                "type": "backend_dataset",
                "datasetId": dataset["datasetId"],
                "name": dataset["name"],
                "format": "sql",
                "fields": dataset["fields"],
            }
        ],
        "filters": [],
        "views": [
            {
                "id": "metric-sales",
                "type": "metric",
                "datasetId": dataset["datasetId"],
                "order": 1,
                "layout": {"width": 4, "height": 160},
                "title": "Sales",
                "field": "sales",
                "aggregation": "sum",
            }
        ],
    }


class SQLDatasetTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.datasets_patch = patch.object(
            dataset_service,
            "DATASETS_DIR",
            self.root / "datasets",
        )
        self.connections_patch = patch.object(
            sql_connection_service,
            "SQL_CONNECTIONS_DIR",
            self.root / "connections",
        )
        self.encryption_key_path_patch = patch.object(
            sql_connection_service,
            "SQL_CREDENTIALS_KEY_PATH",
            self.root / "sql_credentials_encryption.key",
        )
        self.preview_patch = patch(
            "app.services.preview_service.PREVIEW_DATA_DIR",
            self.root / "previews",
        )
        self.environment_patch = patch.dict(
            os.environ,
            {"SQL_CREDENTIALS_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii")},
        )
        for patcher in (
            self.datasets_patch,
            self.connections_patch,
            self.encryption_key_path_patch,
            self.preview_patch,
            self.environment_patch,
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.temp_dir.cleanup)

    def _client(self, user_id: str) -> TestClient:
        app = FastAPI()
        app.include_router(datasets_router)
        app.dependency_overrides[auth_service.get_current_active_user] = lambda: (
            auth_service.User(id=user_id, email=f"{user_id}@example.com")
        )
        return TestClient(app)

    def _connect_sqlite(self, client: TestClient):
        return client.post(
            "/datasets/sql/connections",
            data={"dialect": "sqlite", "name": "local"},
            files={
                "database_file": (
                    "sales.sqlite",
                    _sqlite_database_bytes(),
                    "application/octet-stream",
                )
            },
        )

    def test_sqlite_table_is_added_previewed_and_secrets_stay_server_side(self):
        owner = self._client("user-1")
        connected = self._connect_sqlite(owner)
        self.assertEqual(connected.status_code, 200, connected.text)
        connection = connected.json()
        self.assertEqual(connection["tables"], [{"schema": "", "name": "sales"}])
        self.assertNotIn("config", connection)

        dataset_response = owner.post(
            f"/datasets/sql/connections/{connection['connectionId']}/datasets",
            json={"table": "sales"},
        )
        self.assertEqual(dataset_response.status_code, 200, dataset_response.text)
        dataset = dataset_response.json()
        self.assertEqual(dataset["format"], "sql")
        self.assertEqual(dataset["fields"], ["region", "sales"])

        invalid_table = owner.post(
            f"/datasets/sql/connections/{connection['connectionId']}/datasets",
            json={"table": "sales; DROP TABLE sales"},
        )
        self.assertEqual(invalid_table.status_code, 400)

        preview = owner.get(f"/datasets/{dataset['datasetId']}/preview?limit=1")
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["rows"], [{"region": "North", "sales": 10}])

        stored_connection = (
            self.root
            / "connections"
            / "user-1"
            / connection["connectionId"]
            / "connection.json"
        ).read_text(encoding="utf-8")
        self.assertNotIn("databasePath", stored_connection)
        self.assertNotIn("password", stored_connection)

        foreign = self._client("user-2")
        self.assertEqual(
            foreign.get(
                f"/datasets/sql/connections/{connection['connectionId']}/tables"
            ).status_code,
            404,
        )
        self.assertEqual(
            owner.delete(
                f"/datasets/sql/connections/{connection['connectionId']}"
            ).status_code,
            409,
        )

        deleted = owner.delete(f"/datasets/{dataset['datasetId']}")
        self.assertEqual(deleted.status_code, 200)
        self.assertFalse(
            (
                self.root
                / "connections"
                / "user-1"
                / connection["connectionId"]
            ).exists()
        )

    def test_table_list_and_small_preview_are_cached(self):
        client = self._client("user-1")
        with patch.object(
            sql_connection_service,
            "_list_tables",
            wraps=sql_connection_service._list_tables,
        ) as list_tables_spy:
            connected = self._connect_sqlite(client)
            self.assertEqual(connected.status_code, 200, connected.text)
            connection_id = connected.json()["connectionId"]
            self.assertEqual(
                sql_connection_service.list_tables("user-1", connection_id),
                [{"schema": "", "name": "sales"}],
            )
            self.assertEqual(list_tables_spy.call_count, 1)

        with patch.object(
            sql_connection_service,
            "_read_table",
            wraps=sql_connection_service._read_table,
        ) as read_table_spy:
            dataset_response = client.post(
                f"/datasets/sql/connections/{connection_id}/datasets",
                json={"table": "sales"},
            )
            self.assertEqual(dataset_response.status_code, 200, dataset_response.text)
            dataset_id = dataset_response.json()["datasetId"]

            first_preview = client.get(
                f"/datasets/{dataset_id}/preview?limit=1"
            )
            second_preview = client.get(
                f"/datasets/{dataset_id}/preview?limit=1"
            )
            self.assertEqual(first_preview.status_code, 200, first_preview.text)
            self.assertEqual(second_preview.status_code, 200, second_preview.text)
            self.assertEqual(first_preview.json(), second_preview.json())
            self.assertEqual(read_table_spy.call_count, 1)

    def test_sql_table_preview_reports_rows_and_actionable_error_codes(self):
        client = self._client("user-1")
        connection = self._connect_sqlite(client).json()
        endpoint = (
            f"/datasets/sql/connections/{connection['connectionId']}/preview"
        )

        preview = client.post(endpoint, json={"table": "sales"})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["fields"], ["region", "sales"])
        self.assertEqual(
            preview.json()["rows"],
            [{"region": "North", "sales": 10}, {"region": "South", "sales": 20}],
        )
        self.assertEqual(preview.json()["returnedRows"], 2)

        unavailable = client.post(endpoint, json={"table": "missing"})
        self.assertEqual(unavailable.status_code, 400)
        self.assertEqual(
            unavailable.json()["detail"],
            {"code": "sql_table_unavailable"},
        )
        permission_error = ProgrammingError(
            "SELECT ...",
            {},
            Exception("permission denied for table sales"),
        )
        self.assertEqual(
            sql_connection_service._classify_sql_error(permission_error),
            "sql_permission_denied",
        )

    def test_sqlite_connection_is_read_only(self):
        response = self._connect_sqlite(self._client("user-1"))
        connection_id = response.json()["connectionId"]
        connection = sql_connection_service.get_connection("user-1", connection_id)
        assert connection is not None
        engine = sql_connection_service._build_engine(connection["config"])
        try:
            with engine.connect() as database:
                with self.assertRaises(SQLAlchemyError):
                    database.exec_driver_sql(
                        "INSERT INTO sales (region, sales) VALUES ('West', 50)"
                    )
        finally:
            engine.dispose()

    def test_preview_and_download_export_sql_as_credential_free_csv_snapshot(self):
        client = self._client("user-1")
        connection = self._connect_sqlite(client).json()
        dataset = client.post(
            f"/datasets/sql/connections/{connection['connectionId']}/datasets",
            json={"table": "sales"},
        ).json()
        schema = _export_schema(dataset)

        preview_service = PreviewService(ttl_seconds=60)
        with patch.object(
            dataset_service,
            "get_dataset_dataframe",
            wraps=dataset_service.get_dataset_dataframe,
        ) as get_dataframe_spy:
            preview = preview_service.create_preview("user-1", schema)
            preview_data = preview_service.get_preview(preview["sessionId"])
            preview_source = preview_data["schema"]["dataSources"][0]
            self.assertEqual(preview_source["format"], "csv")
            self.assertNotIn("connectionId", preview_source)
            snapshot_path = Path(preview_data["datasetsPaths"][dataset["datasetId"]])
            self.assertIn("North,10", snapshot_path.read_text(encoding="utf-8"))
            preview_service.delete_preview(preview["sessionId"], "user-1")
            self.assertTrue(snapshot_path.exists())

            reopened_preview = preview_service.create_preview("user-1", schema)
            reopened_data = preview_service.get_preview(reopened_preview["sessionId"])
            self.assertEqual(
                Path(reopened_data["datasetsPaths"][dataset["datasetId"]]),
                snapshot_path,
            )
            self.assertEqual(get_dataframe_spy.call_count, 1)
            preview_service.delete_preview(reopened_preview["sessionId"], "user-1")

            archive_buffer = build_dashboard_zip("user-1", schema)
            self.assertEqual(get_dataframe_spy.call_count, 2)

        with zipfile.ZipFile(archive_buffer) as archive:
            snapshot = archive.read(f"data/{dataset['datasetId']}.csv").decode("utf-8")
            requirements = archive.read("requirements.txt").decode("utf-8")
            app_code = archive.read("app.py").decode("utf-8")
        self.assertIn("North,10", snapshot)
        self.assertNotIn("psycopg", requirements)
        self.assertNotIn("configEncrypted", app_code)
        self.assertNotIn("SQL_CREDENTIALS_ENCRYPTION_KEY", app_code)

    def test_encryption_key_is_generated_once_and_reused_without_environment_key(self):
        client = self._client("user-1")
        with patch.dict(os.environ, {"SQL_CREDENTIALS_ENCRYPTION_KEY": ""}):
            response = self._connect_sqlite(client)
            self.assertEqual(response.status_code, 200, response.text)
            generated_key = sql_connection_service.SQL_CREDENTIALS_KEY_PATH.read_bytes()

            connection_id = response.json()["connectionId"]
            dataset_response = client.post(
                f"/datasets/sql/connections/{connection_id}/datasets",
                json={"table": "sales"},
            )
            self.assertEqual(dataset_response.status_code, 200, dataset_response.text)

            preview = client.get(
                f"/datasets/{dataset_response.json()['datasetId']}/preview"
            )
            self.assertEqual(preview.status_code, 200, preview.text)
            self.assertEqual(
                sql_connection_service.SQL_CREDENTIALS_KEY_PATH.read_bytes(),
                generated_key,
            )

        engine = sql_connection_service._build_engine(
            {
                "dialect": "postgresql",
                "host": "db.example",
                "port": 5432,
                "database": "analytics",
                "username": "name@host",
                "password": "p@ss:/?#",
            }
        )
        self.assertEqual(engine.url.username, "name@host")
        self.assertEqual(engine.url.password, "p@ss:/?#")
        self.assertEqual(engine.url.query["connect_timeout"], "5")
        engine.dispose()

    def test_invalid_sqlite_file_is_rejected_without_leaving_connection_data(self):
        response = self._client("user-1").post(
            "/datasets/sql/connections",
            data={"dialect": "sqlite", "name": "invalid"},
            files={
                "database_file": (
                    "not-a-database.sqlite",
                    b"not a sqlite database",
                    "application/octet-stream",
                )
            },
        )
        self.assertEqual(response.status_code, 400)
        user_connections = self.root / "connections" / "user-1"
        self.assertEqual(
            list(user_connections.iterdir()) if user_connections.exists() else [],
            [],
        )

    def test_postgres_credentials_are_encrypted_before_persistence(self):
        engine = MagicMock()
        engine.dialect.name = "postgresql"
        with (
            patch.object(sql_connection_service, "_build_engine", return_value=engine),
            patch.object(
                sql_connection_service,
                "_list_tables",
                return_value=[{"schema": "public", "name": "sales"}],
            ),
        ):
            connection = sql_connection_service.create_connection(
                "user-1",
                "Remote database",
                {
                    "dialect": "postgresql",
                    "host": "db.example",
                    "port": "5432",
                    "database": "analytics",
                    "username": "reporter",
                    "password": "top-secret-test-password",
                },
            )

        metadata_path = (
            self.root
            / "connections"
            / "user-1"
            / connection["connectionId"]
            / "connection.json"
        )
        metadata = metadata_path.read_text(encoding="utf-8")
        self.assertNotIn("top-secret-test-password", metadata)
        self.assertNotIn("reporter", metadata)
        stored_connection = sql_connection_service.get_connection(
            "user-1",
            connection["connectionId"],
        )
        assert stored_connection is not None
        self.assertEqual(
            stored_connection["config"]["password"],
            "top-secret-test-password",
        )


if __name__ == "__main__":
    unittest.main()
