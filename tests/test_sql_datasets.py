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
        self._reset_sql_caches()
        self.addCleanup(self._reset_sql_caches)
        self.addCleanup(self.temp_dir.cleanup)

    @staticmethod
    def _reset_sql_caches() -> None:
        with sql_connection_service._cache_lock:
            sql_connection_service._tables_list_cache.clear()
            sql_connection_service._table_preview_cache.clear()
            sql_connection_service._table_preview_cache_size = 0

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
            (self.root / "connections" / "user-1" / connection["connectionId"]).exists()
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
            "get_connection",
            wraps=sql_connection_service.get_connection,
        ) as get_connection_spy:
            cached_tables_response = client.get(
                f"/datasets/sql/connections/{connection_id}/tables"
            )
            self.assertEqual(cached_tables_response.status_code, 200)
            self.assertEqual(get_connection_spy.call_count, 0)

        with (
            patch.object(
                sql_connection_service,
                "_read_table",
                wraps=sql_connection_service._read_table,
            ) as read_table_spy,
            patch.object(
                dataset_service,
                "get_dataset_path",
                wraps=dataset_service.get_dataset_path,
            ) as get_dataset_path_spy,
        ):
            dataset_response = client.post(
                f"/datasets/sql/connections/{connection_id}/datasets",
                json={"table": "sales"},
            )
            self.assertEqual(dataset_response.status_code, 200, dataset_response.text)
            dataset_id = dataset_response.json()["datasetId"]

            first_preview = client.get(f"/datasets/{dataset_id}/preview?limit=1")
            second_preview = client.get(f"/datasets/{dataset_id}/preview?limit=1")
            self.assertEqual(first_preview.status_code, 200, first_preview.text)
            self.assertEqual(second_preview.status_code, 200, second_preview.text)
            self.assertEqual(first_preview.json(), second_preview.json())
            self.assertEqual(read_table_spy.call_count, 1)
            self.assertEqual(get_dataset_path_spy.call_count, 0)

        # On a cold table cache, read_connection_table decrypts credentials and
        # opens a DB Engine only once for both table validation and reading.
        self._reset_sql_caches()
        with (
            patch.object(
                sql_connection_service,
                "get_connection",
                wraps=sql_connection_service.get_connection,
            ) as cold_get_connection_spy,
            patch.object(
                sql_connection_service,
                "_build_engine",
                wraps=sql_connection_service._build_engine,
            ) as cold_build_engine_spy,
        ):
            dataframe = sql_connection_service.read_connection_table(
                "user-1",
                connection_id,
                None,
                "sales",
                limit=1,
            )
            self.assertEqual(len(dataframe), 1)
            self.assertEqual(cold_get_connection_spy.call_count, 1)
            self.assertEqual(cold_build_engine_spy.call_count, 1)

    def test_sql_table_preview_reports_rows_and_actionable_error_codes(self):
        client = self._client("user-1")
        connection = self._connect_sqlite(client).json()
        endpoint = f"/datasets/sql/connections/{connection['connectionId']}/preview"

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
            snapshot = archive.read(
                f"dashboard_project/data/{dataset['datasetId']}.csv"
            ).decode("utf-8")
            requirements = archive.read("dashboard_project/requirements.txt").decode(
                "utf-8"
            )
            app_code = archive.read("dashboard_project/app.py").decode("utf-8")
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

        with patch.object(
            sql_connection_service.socket,
            "getaddrinfo",
            return_value=[(2, 1, 6, "", ("93.184.216.34", 5432))],
        ):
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
        self.assertIn(
            "default_transaction_read_only=on",
            engine.url.query["options"],
        )
        self.assertIn(
            f"statement_timeout={sql_connection_service.SQL_STATEMENT_TIMEOUT_MS}",
            engine.url.query["options"],
        )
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
            ) as list_tables_mock,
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

        list_tables_mock.assert_called_once_with(
            engine.connect.return_value.__enter__.return_value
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

    def test_sql_dataset_opens_directly_from_meta_via_registry(self):
        from app.domain.datasets import SQLDataset, dataset_registry

        client = self._client("user-1")
        connection = self._connect_sqlite(client).json()
        dataset_meta = client.post(
            f"/datasets/sql/connections/{connection['connectionId']}/datasets",
            json={"table": "sales"},
        ).json()

        opened = dataset_registry.open(meta=dataset_meta)
        self.assertIsInstance(opened, SQLDataset)
        dataframe = opened.read_dataframe(nrows=1)
        self.assertEqual(
            dataframe.to_dict(orient="records"), [{"region": "North", "sales": 10}]
        )

        # Authenticated user_id passed to get_dataset_dataframe overrides userId in meta.json
        tampered_meta = {**dataset_meta, "userId": "other-user"}
        df_via_service = dataset_service.get_dataset_dataframe(
            "user-1",
            dataset_meta["datasetId"],
            nrows=1,
            meta=tampered_meta,
        )
        assert df_via_service is not None
        self.assertEqual(
            df_via_service.to_dict(orient="records"),
            [{"region": "North", "sales": 10}],
        )

        # Missing required identifiers must fail explicitly
        with self.assertRaises(ValueError):
            dataset_registry.open(format_name="sql", table="sales")

        # Legacy CSV without meta.json still loads via get_dataset_dataframe without explicit path
        legacy_dir = self.root / "datasets" / "user-1" / "legacy-csv"
        legacy_dir.mkdir(parents=True, exist_ok=True)
        (legacy_dir / "data.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        legacy_df = dataset_service.get_dataset_dataframe("user-1", "legacy-csv")
        assert legacy_df is not None
        self.assertEqual(legacy_df.to_dict(orient="records"), [{"a": 1, "b": 2}])

    def test_snapshot_cache_protects_active_preview_and_clears_on_dataset_delete(self):
        client = self._client("user-1")
        connection = self._connect_sqlite(client).json()
        dataset = client.post(
            f"/datasets/sql/connections/{connection['connectionId']}/datasets",
            json={"table": "sales"},
        ).json()
        schema = _export_schema(dataset)

        preview_svc = PreviewService(ttl_seconds=60)
        created = preview_svc.create_preview("user-1", schema)
        preview_data = preview_svc.get_preview(created["sessionId"])
        snapshot_path = Path(preview_data["datasetsPaths"][dataset["datasetId"]])
        self.assertTrue(snapshot_path.exists())

        # Backdate snapshot past TTL while the preview session is still active
        expired_mtime = snapshot_path.stat().st_mtime - 600
        os.utime(snapshot_path, (expired_mtime, expired_mtime))
        preview_svc._cleanup_snapshot_cache(snapshot_path.parent)
        self.assertTrue(snapshot_path.exists())

        # Once the session closes, cleanup removes the expired snapshot
        preview_svc.delete_preview(created["sessionId"], "user-1")
        preview_svc._cleanup_snapshot_cache(snapshot_path.parent)
        self.assertFalse(snapshot_path.exists())

        # Deleting the dataset removes its cached snapshot immediately
        recreated = preview_svc.create_preview("user-1", schema)
        preview_svc.delete_preview(recreated["sessionId"], "user-1")
        self.assertTrue(snapshot_path.exists())
        self.assertEqual(
            client.delete(f"/datasets/{dataset['datasetId']}").status_code, 200
        )
        self.assertFalse(snapshot_path.exists())

    def test_full_table_read_rejects_tables_exceeding_row_limit(self):
        client = self._client("user-1")
        connection = self._connect_sqlite(client).json()
        connection_id = connection["connectionId"]

        with patch.object(sql_connection_service, "SQL_MAX_TABLE_ROWS", 1):
            # Explicit limit (preview) still works even when table has 2 rows
            sample = sql_connection_service.read_connection_table(
                "user-1",
                connection_id,
                None,
                "sales",
                limit=1,
            )
            self.assertEqual(len(sample), 1)

            # Full read (limit=None) rejects tables exceeding SQL_MAX_TABLE_ROWS
            with self.assertRaises(sql_connection_service.SQLConnectionError) as ctx:
                sql_connection_service.read_connection_table(
                    "user-1",
                    connection_id,
                    None,
                    "sales",
                    limit=None,
                )
            self.assertEqual(ctx.exception.code, "sql_query_failed")

    def test_postgres_blocks_private_hosts_unless_explicitly_allowed(self):
        base_config = {
            "dialect": "postgresql",
            "port": 5432,
            "database": "analytics",
            "username": "reporter",
            "password": "secret",
        }
        blocked_hosts = (
            "127.0.0.1",
            "::1",
            "::ffff:127.0.0.1",
            "169.254.169.254",
            "10.0.0.5",
            "100.64.0.1",
            "224.0.0.1",
        )
        with patch.dict(os.environ, {"ALLOW_PRIVATE_SQL_HOSTS": ""}):
            for host in blocked_hosts:
                with self.assertRaises(
                    sql_connection_service.SQLConnectionError
                ) as ctx:
                    sql_connection_service._build_engine({**base_config, "host": host})
                self.assertEqual(ctx.exception.code, "sql_connection_unavailable")

            with patch.object(
                sql_connection_service.socket,
                "getaddrinfo",
                return_value=[(2, 1, 6, "", ("127.0.0.1", 5432))],
            ):
                with self.assertRaises(
                    sql_connection_service.SQLConnectionError
                ) as ctx:
                    sql_connection_service._build_engine(
                        {**base_config, "host": "internal.local"}
                    )
                self.assertEqual(ctx.exception.code, "sql_connection_unavailable")

            public_engine = sql_connection_service._build_engine(
                {**base_config, "host": "93.184.216.34"}
            )
            public_engine.dispose()

        with patch.dict(os.environ, {"ALLOW_PRIVATE_SQL_HOSTS": "true"}):
            local_engine = sql_connection_service._build_engine(
                {**base_config, "host": "127.0.0.1"}
            )
            local_engine.dispose()

    def test_invalid_encryption_key_returns_503(self):
        client = self._client("user-1")
        with patch.dict(
            os.environ,
            {"SQL_CREDENTIALS_ENCRYPTION_KEY": "not-a-valid-fernet-key"},
        ):
            response = self._connect_sqlite(client)
            self.assertEqual(response.status_code, 503)

    def test_oversized_sql_snapshot_uses_session_dir_and_cleans_up_on_update_and_delete(
        self,
    ):
        client = self._client("user-1")
        connection = self._connect_sqlite(client).json()
        dataset = client.post(
            f"/datasets/sql/connections/{connection['connectionId']}/datasets",
            json={"table": "sales"},
        ).json()
        schema = _export_schema(dataset)

        with patch("app.services.preview_service.SQL_PREVIEW_CACHE_MAX_BYTES", 1):
            preview_svc = PreviewService(ttl_seconds=60)
            created = preview_svc.create_preview("user-1", schema)
            first_preview = preview_svc.get_preview(created["sessionId"])
            first_snapshot = Path(first_preview["datasetsPaths"][dataset["datasetId"]])
            first_session_dir = first_snapshot.parent

            self.assertTrue(first_snapshot.exists())
            self.assertNotEqual(first_session_dir.name, "cache")

            updated = preview_svc.update_preview(
                created["sessionId"],
                "user-1",
                schema,
            )
            self.assertEqual(updated["revision"], 2)
            second_preview = preview_svc.get_preview(created["sessionId"])
            second_snapshot = Path(
                second_preview["datasetsPaths"][dataset["datasetId"]]
            )
            second_session_dir = second_snapshot.parent

            self.assertFalse(first_session_dir.exists())
            self.assertTrue(second_snapshot.exists())

            preview_svc.delete_preview(created["sessionId"], "user-1")
            self.assertFalse(second_session_dir.exists())

    def test_postgres_table_listing_uses_single_query_null_pool_and_safe_quoting(self):
        from sqlalchemy.pool import NullPool

        # 1. PostgreSQL Engine uses NullPool without pool_pre_ping
        with patch.object(
            sql_connection_service.socket,
            "getaddrinfo",
            return_value=[(2, 1, 6, "", ("93.184.216.34", 5432))],
        ):
            pg_engine = sql_connection_service._build_engine(
                {
                    "dialect": "postgresql",
                    "host": "db.example",
                    "port": 5432,
                    "database": "analytics",
                    "username": "reporter",
                    "password": "secret",
                }
            )
        try:
            self.assertIsInstance(pg_engine.pool, NullPool)
            self.assertFalse(pg_engine.pool._pre_ping)
        finally:
            pg_engine.dispose()

        # 2. PostgreSQL _list_tables runs a single pg_catalog query with privilege filters
        fake_pg_connection = MagicMock()
        fake_pg_connection.dialect.name = "postgresql"
        fake_pg_connection.execute.return_value.fetchall.return_value = [
            ("public", "orders"),
            ("analytics", "sales"),
        ]
        tables = sql_connection_service._list_tables(fake_pg_connection)
        self.assertEqual(
            tables,
            [
                {"schema": "public", "name": "orders"},
                {"schema": "analytics", "name": "sales"},
            ],
        )
        fake_pg_connection.execute.assert_called_once()
        executed_sql = str(fake_pg_connection.execute.call_args.args[0])
        self.assertIn("pg_catalog.pg_class", executed_sql)
        self.assertIn("has_table_privilege", executed_sql)
        self.assertIn("has_schema_privilege", executed_sql)

        # 3. Direct quoted SELECT reads tables with spaces/quotes without reflection
        quoted_db_path = self.root / "quoted.sqlite"
        sqlite_conn = sqlite3.connect(quoted_db_path)
        sqlite_conn.execute(
            'CREATE TABLE "my ""sales"" table" (region TEXT, amount INTEGER)'
        )
        sqlite_conn.execute('INSERT INTO "my ""sales"" table" VALUES (\'East\', 42)')
        sqlite_conn.commit()
        sqlite_conn.close()

        sqlite_engine = sql_connection_service._build_engine(
            {"dialect": "sqlite", "databasePath": str(quoted_db_path)}
        )
        try:
            self.assertIsInstance(sqlite_engine.pool, NullPool)
            with sqlite_engine.connect() as db_conn:
                dataframe = sql_connection_service._read_table_from_connection(
                    db_conn,
                    None,
                    'my "sales" table',
                    limit=10,
                )
            self.assertEqual(
                dataframe.to_dict(orient="records"),
                [{"region": "East", "amount": 42}],
            )
        finally:
            sqlite_engine.dispose()


if __name__ == "__main__":
    unittest.main()
