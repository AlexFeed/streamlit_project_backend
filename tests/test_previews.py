import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import preview_routes
from app.services import auth_service, dataset_service
from app.services.preview_runtime_service import (
    PreviewRuntimeService,
    preview_runtime_service,
)
from app.services.preview_service import PreviewNotFoundError, PreviewService


def make_preview_schema(
    title: str = "Sales dashboard",
    data_sources: list[dict] | None = None,
) -> dict:
    sources = (
        [
            {
                "type": "backend_dataset",
                "datasetId": "dataset-1",
                "name": "sales.csv",
                "fields": ["date", "region", "sales"],
            }
        ]
        if data_sources is None
        else data_sources
    )
    return {
        "version": 2,
        "dashboard": {
            "title": title,
            "grid": {"columns": 12},
        },
        "dataSources": sources,
        "filters": [],
        "views": [
            {
                "id": "metric-1",
                "type": "metric",
                "datasetId": "dataset-1",
                "order": 1,
                "layout": {"width": 4, "height": 160},
                "title": "Total",
                "field": "sales",
                "aggregation": "sum",
            }
        ],
    }


# --- HTTP API routes (/preview) ---


class PreviewRoutesTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.datasets_dir = Path(self.temp_dir.name)
        self.service = PreviewService(
            ttl_seconds=60,
            public_url="http://preview.test/",
        )

        self.datasets_patch = patch.object(
            dataset_service,
            "DATASETS_DIR",
            self.datasets_dir,
        )
        self.service_patch = patch.object(
            preview_routes,
            "preview_service",
            self.service,
        )
        self.datasets_patch.start()
        self.service_patch.start()
        self.addCleanup(self.service_patch.stop)
        self.addCleanup(self.datasets_patch.stop)
        self.addCleanup(self.temp_dir.cleanup)

    def _make_client(self, user_id: str | None = "user-1") -> TestClient:
        app = FastAPI()
        app.include_router(preview_routes.router)
        if user_id is not None:
            app.dependency_overrides[auth_service.get_current_active_user] = lambda: (
                auth_service.User(
                    id=user_id,
                    email=f"{user_id}@example.com",
                )
            )
        return TestClient(app)

    def _create_dataset(
        self,
        user_id: str,
        dataset_id: str = "dataset-1",
        content: str = "region,sales\nA,10\n",
    ) -> Path:
        data_dir = self.datasets_dir / user_id / dataset_id
        data_dir.mkdir(parents=True, exist_ok=True)
        file_path = data_dir / "data.csv"
        file_path.write_text(content, encoding="utf-8")
        return file_path

    def test_full_preview_http_lifecycle(self):
        self._create_dataset("user-1", "dataset-1")
        owner_client = self._make_client("user-1")
        anon_client = self._make_client(user_id=None)

        created = owner_client.post("/preview", json={"schema": make_preview_schema()})
        self.assertEqual(created.status_code, 200)
        created_body = created.json()
        session_id = created_body["sessionId"]
        self.assertEqual(created_body["revision"], 1)
        self.assertEqual(created_body["expiresIn"], 60)
        self.assertTrue(created_body["previewUrl"].startswith("http://preview.test/?"))
        self.assertIn(f"session_id={session_id}", created_body["previewUrl"])
        self.assertIn("revision=1", created_body["previewUrl"])
        self.assertIn("embed=true", created_body["previewUrl"])

        # Preview runtime reads the session without bearer auth
        fetched = anon_client.get(f"/preview/{session_id}")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json()["revision"], 1)
        self.assertIn("dataset-1", fetched.json()["datasetsPaths"])

        updated = owner_client.put(
            f"/preview/{session_id}",
            json={"schema": make_preview_schema(title="Updated dashboard")},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["revision"], 2)
        self.assertIn("revision=2", updated.json()["previewUrl"])

        refetched = anon_client.get(f"/preview/{session_id}")
        self.assertEqual(
            refetched.json()["schema"]["dashboard"]["title"],
            "Updated dashboard",
        )

        deleted = owner_client.delete(f"/preview/{session_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json(), {"deleted": True})
        self.assertEqual(anon_client.get(f"/preview/{session_id}").status_code, 404)

    def test_create_and_update_validate_schema_and_data_sources(self):
        self._create_dataset("user-1", "dataset-1")
        self._create_dataset("user-2", "foreign-ds")
        client = self._make_client("user-1")

        session_id = client.post(
            "/preview",
            json={"schema": make_preview_schema()},
        ).json()["sessionId"]

        invalid_cases = [
            ("missing_schema", {}, 422),
            ("non_dict_schema", {"schema": "not-a-dict"}, 422),
            ("invalid_schema_v2", {"schema": {"version": 999}}, 422),
            (
                "empty_data_sources",
                {"schema": make_preview_schema(data_sources=[])},
                422,
            ),
            (
                "missing_dataset_id",
                {
                    "schema": make_preview_schema(
                        data_sources=[{"type": "backend_dataset", "name": "sales.csv"}]
                    )
                },
                400,
            ),
            (
                "missing_dataset_file",
                {
                    "schema": make_preview_schema(
                        data_sources=[
                            {
                                "type": "backend_dataset",
                                "datasetId": "does-not-exist",
                                "name": "sales.csv",
                            }
                        ]
                    )
                },
                400,
            ),
            (
                "foreign_user_dataset",
                {
                    "schema": make_preview_schema(
                        data_sources=[
                            {
                                "type": "backend_dataset",
                                "datasetId": "foreign-ds",
                                "name": "sales.csv",
                            }
                        ]
                    )
                },
                400,
            ),
        ]

        for label, payload, expected_status in invalid_cases:
            with self.subTest(endpoint="POST", case=label):
                self.assertEqual(
                    client.post("/preview", json=payload).status_code,
                    expected_status,
                )
            with self.subTest(endpoint="PUT", case=label):
                self.assertEqual(
                    client.put(f"/preview/{session_id}", json=payload).status_code,
                    expected_status,
                )

    def test_foreign_user_cannot_update_or_delete_preview_session(self):
        self._create_dataset("user-1", "dataset-1")
        self._create_dataset("user-2", "dataset-1")
        owner_client = self._make_client("user-1")
        other_client = self._make_client("user-2")

        session_id = owner_client.post(
            "/preview",
            json={"schema": make_preview_schema(title="Owner title")},
        ).json()["sessionId"]

        put_response = other_client.put(
            f"/preview/{session_id}",
            json={"schema": make_preview_schema(title="Hijacked")},
        )
        delete_response = other_client.delete(f"/preview/{session_id}")

        self.assertEqual(put_response.status_code, 403)
        self.assertEqual(delete_response.status_code, 403)

        session = owner_client.get(f"/preview/{session_id}").json()
        self.assertEqual(session["revision"], 1)
        self.assertEqual(session["schema"]["dashboard"]["title"], "Owner title")

    def test_missing_session_returns_404_across_get_put_and_delete(self):
        client = self._make_client("user-1")

        self.assertEqual(client.get("/preview/missing-id").status_code, 404)
        self.assertEqual(
            client.put(
                "/preview/missing-id",
                json={"schema": make_preview_schema()},
            ).status_code,
            404,
        )
        self.assertEqual(client.delete("/preview/missing-id").status_code, 404)

    def test_mutation_routes_require_authentication(self):
        anon_client = self._make_client(user_id=None)

        self.assertEqual(
            anon_client.post(
                "/preview", json={"schema": make_preview_schema()}
            ).status_code,
            401,
        )
        self.assertEqual(
            anon_client.put(
                "/preview/any-id",
                json={"schema": make_preview_schema()},
            ).status_code,
            401,
        )
        self.assertEqual(anon_client.delete("/preview/any-id").status_code, 401)


# --- Session storage & TTL behavior (PreviewService) ---


class PreviewServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root_dir = Path(self.temp_dir.name)
        self.addCleanup(self.temp_dir.cleanup)

    def test_creates_preview_with_multiple_datasets(self):
        path_a = self.root_dir / "sales.csv"
        path_b = self.root_dir / "targets.csv"
        path_a.write_text("region,sales\nA,10\n", encoding="utf-8")
        path_b.write_text("region,target\nA,15\n", encoding="utf-8")

        schema = make_preview_schema(
            data_sources=[
                {"type": "backend_dataset", "datasetId": "ds-a", "name": "sales.csv"},
                {"type": "backend_dataset", "datasetId": "ds-b", "name": "targets.csv"},
            ]
        )
        service = PreviewService(ttl_seconds=60)

        def resolve_dataset_path(user_id: str, dataset_id: str) -> Path:
            return path_a if dataset_id == "ds-a" else path_b

        with patch(
            "app.services.preview_service.get_dataset_path",
            side_effect=resolve_dataset_path,
        ):
            created = service.create_preview("user-1", schema)
            session = service.get_preview(created["sessionId"])

            self.assertEqual(len(session["datasetsPaths"]), 2)
            self.assertEqual(session["datasetsPaths"]["ds-a"], str(path_a.resolve()))
            self.assertEqual(session["datasetsPaths"]["ds-b"], str(path_b.resolve()))

    def test_expired_session_is_cleaned_up_on_access(self):
        dataset_path = self.root_dir / "data.csv"
        dataset_path.write_text("region,sales\nA,10\n", encoding="utf-8")
        service = PreviewService(ttl_seconds=60)
        clock = [100.0]

        with (
            patch(
                "app.services.preview_service.get_dataset_path",
                return_value=dataset_path,
            ),
            patch(
                "app.services.preview_service.time.monotonic",
                side_effect=lambda: clock[0],
            ),
        ):
            session_id = service.create_preview("user-1", make_preview_schema())[
                "sessionId"
            ]

            clock[0] = 161.0
            with self.assertRaises(PreviewNotFoundError):
                service.get_preview(session_id)
            with self.assertRaises(PreviewNotFoundError):
                service.update_preview(session_id, "user-1", make_preview_schema())
            with self.assertRaises(PreviewNotFoundError):
                service.delete_preview(session_id, "user-1")

    def test_get_preview_extends_session_ttl(self):
        dataset_path = self.root_dir / "data.csv"
        dataset_path.write_text("region,sales\nA,10\n", encoding="utf-8")
        service = PreviewService(ttl_seconds=60)
        clock = [100.0]

        with (
            patch(
                "app.services.preview_service.get_dataset_path",
                return_value=dataset_path,
            ),
            patch(
                "app.services.preview_service.time.monotonic",
                side_effect=lambda: clock[0],
            ),
        ):
            session_id = service.create_preview("user-1", make_preview_schema())[
                "sessionId"
            ]

            # Reading at t=150 slides expiry to t=210
            clock[0] = 150.0
            self.assertEqual(service.get_preview(session_id)["revision"], 1)

            clock[0] = 200.0
            self.assertEqual(service.get_preview(session_id)["revision"], 1)

            clock[0] = 261.0
            with self.assertRaises(PreviewNotFoundError):
                service.get_preview(session_id)


# --- Streamlit preview subprocess lifecycle (PreviewRuntimeService) ---


class PreviewRuntimeServiceTests(unittest.TestCase):
    def test_start_is_idempotent_and_fails_when_script_missing(self):
        runtime = PreviewRuntimeService()
        fake_process = MagicMock()
        fake_process.poll.return_value = None

        with patch(
            "app.services.preview_runtime_service.subprocess.Popen",
            return_value=fake_process,
        ) as popen_mock:
            runtime.start()
            self.assertTrue(runtime.is_running())
            runtime.start()
            self.assertEqual(popen_mock.call_count, 1)

        missing_runtime = PreviewRuntimeService()
        missing_runtime.preview_app_path = Path("non_existent_preview_render.py")
        with self.assertRaises(FileNotFoundError):
            missing_runtime.start()

    def test_stop_terminates_process_and_kills_on_timeout(self):
        runtime = PreviewRuntimeService()
        graceful_process = MagicMock()
        graceful_process.poll.return_value = None
        runtime.process = graceful_process

        runtime.stop()
        graceful_process.terminate.assert_called_once()
        graceful_process.wait.assert_called_once_with(timeout=5)
        graceful_process.kill.assert_not_called()
        self.assertIsNone(runtime.process)

        stuck_process = MagicMock()
        stuck_process.poll.return_value = None
        stuck_process.wait.side_effect = [
            subprocess.TimeoutExpired(cmd="streamlit", timeout=5),
            0,
        ]
        runtime.process = stuck_process

        runtime.stop()
        stuck_process.terminate.assert_called_once()
        stuck_process.kill.assert_called_once()
        self.assertEqual(stuck_process.wait.call_count, 2)
        self.assertIsNone(runtime.process)


class PreviewRenderTests(unittest.TestCase):
    def test_preview_render_loads_excel_without_explicit_format_and_cp1251_csv(self):
        import io

        import pandas as pd
        from fastapi import UploadFile
        from streamlit.testing.v1 import AppTest

        preview_script = (
            Path(__file__).resolve().parents[1]
            / "app"
            / "services"
            / "renderers"
            / "preview_render.py"
        )

        excel_buffer = io.BytesIO()
        with pd.ExcelWriter(excel_buffer, engine="openpyxl") as writer:
            pd.DataFrame({"amount": [1]}).to_excel(
                writer,
                sheet_name="Ignored",
                index=False,
            )
            pd.DataFrame({"amount": [15, 25]}).to_excel(
                writer,
                sheet_name="TargetSheet",
                index=False,
            )

        with tempfile.TemporaryDirectory() as temp_dir:
            datasets_dir = Path(temp_dir)
            with patch.object(dataset_service, "DATASETS_DIR", datasets_dir):
                excel_meta = dataset_service.save_dataset(
                    user_id="user-1",
                    file=UploadFile(
                        filename="report.xlsx",
                        file=io.BytesIO(excel_buffer.getvalue()),
                    ),
                    sheet_name="TargetSheet",
                )
                csv_meta = dataset_service.save_dataset(
                    user_id="user-1",
                    file=UploadFile(
                        filename="sales_ru.csv",
                        file=io.BytesIO(
                            "город;продажи\nМосква;120\nКазань;80\n".encode("cp1251")
                        ),
                    ),
                    encoding="cp1251",
                )

                # Omit `format` on the Excel source to ensure preview_render resolves by file extension.
                schema = {
                    "version": 2,
                    "dashboard": {
                        "title": "Live Preview Test",
                        "grid": {"columns": 12},
                    },
                    "dataSources": [
                        {
                            "type": "backend_dataset",
                            "datasetId": excel_meta["datasetId"],
                            "name": excel_meta["name"],
                            "sheetName": "TargetSheet",
                            "fields": ["amount"],
                        },
                        {
                            "type": "backend_dataset",
                            "datasetId": csv_meta["datasetId"],
                            "name": csv_meta["name"],
                            "format": "csv",
                            "delimiter": ";",
                            "encoding": "cp1251",
                            "fields": ["город", "продажи"],
                        },
                    ],
                    "filters": [],
                    "views": [
                        {
                            "id": "metric-excel",
                            "type": "metric",
                            "datasetId": excel_meta["datasetId"],
                            "order": 1,
                            "layout": {"width": 6, "height": 120},
                            "title": "Excel total",
                            "field": "amount",
                            "aggregation": "sum",
                        },
                        {
                            "id": "metric-csv",
                            "type": "metric",
                            "datasetId": csv_meta["datasetId"],
                            "order": 2,
                            "layout": {"width": 6, "height": 120},
                            "title": "CSV total",
                            "field": "продажи",
                            "aggregation": "sum",
                        },
                    ],
                }

                service = PreviewService(ttl_seconds=60)
                created = service.create_preview("user-1", schema)
                session_payload = service.get_preview(created["sessionId"])

                mock_response = MagicMock()
                mock_response.status_code = 200
                mock_response.json.return_value = session_payload

                with patch("requests.get", return_value=mock_response) as get_mock:
                    app = AppTest.from_file(preview_script, default_timeout=20)
                    app.query_params["session_id"] = created["sessionId"]
                    app.run()

        get_mock.assert_called_once()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.error), 0)
        self.assertEqual([metric.value for metric in app.metric], ["40", "200"])

    def test_preview_render_invalidates_cache_when_snapshot_file_changes(self):
        import os

        from streamlit.testing.v1 import AppTest

        preview_script = (
            Path(__file__).resolve().parents[1]
            / "app"
            / "services"
            / "renderers"
            / "preview_render.py"
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            snapshot_path = Path(temp_dir) / "cached_snapshot.csv"
            snapshot_path.write_text(
                "region,sales\nNorth,10\nSouth,20\n",
                encoding="utf-8",
            )
            payload = {
                "schema": {
                    "version": 2,
                    "dashboard": {"title": "Snapshot Refresh", "grid": {"columns": 12}},
                    "dataSources": [
                        {
                            "type": "backend_dataset",
                            "datasetId": "ds-sql-1",
                            "name": snapshot_path.name,
                            "format": "csv",
                            "fields": ["region", "sales"],
                        }
                    ],
                    "filters": [],
                    "views": [
                        {
                            "id": "metric-sales",
                            "type": "metric",
                            "datasetId": "ds-sql-1",
                            "order": 1,
                            "layout": {"width": 6, "height": 120},
                            "title": "Sales",
                            "field": "sales",
                            "aggregation": "sum",
                        }
                    ],
                },
                "datasetsPaths": {"ds-sql-1": str(snapshot_path.resolve())},
                "revision": 1,
                "updatedAt": "2026-11-30T10:00:00Z",
            }

            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = payload

            with patch("requests.get", return_value=mock_response):
                app = AppTest.from_file(preview_script, default_timeout=20)
                app.query_params["session_id"] = "session-refresh"
                app.run()
                self.assertEqual([metric.value for metric in app.metric], ["30"])

                # Overwrite the same path with equal byte length and newer mtime
                snapshot_path.write_text(
                    "region,sales\nNorth,10\nSouth,90\n",
                    encoding="utf-8",
                )
                bumped_time = snapshot_path.stat().st_mtime + 2
                os.utime(snapshot_path, (bumped_time, bumped_time))

                app.run()
                self.assertEqual(len(app.exception), 0)
                self.assertEqual(len(app.error), 0)
                self.assertEqual([metric.value for metric in app.metric], ["100"])

    def test_light_theme_preview_uses_light_port_and_embed_options(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            datasets_dir = Path(temp_dir)
            with patch.object(dataset_service, "DATASETS_DIR", datasets_dir):
                from io import BytesIO
                from fastapi import UploadFile

                meta = dataset_service.save_dataset(
                    user_id="user-1",
                    file=UploadFile(
                        filename="sales.csv",
                        file=BytesIO(b"region,sales\nNorth,10\n"),
                    ),
                )
                schema = make_preview_schema(
                    "Light",
                    [
                        {
                            "type": "backend_dataset",
                            "datasetId": meta["datasetId"],
                            "name": meta["name"],
                            "fields": ["region", "sales"],
                        }
                    ],
                )
                schema["dashboard"]["theme"] = "light"

                service = PreviewService(public_url="http://localhost:8501")
                with (
                    patch.object(
                        preview_runtime_service,
                        "is_running",
                        return_value=True,
                    ),
                    patch.object(
                        preview_runtime_service,
                        "ensure_started",
                    ) as ensure_mock,
                ):
                    result = service.create_preview(user_id="user-1", schema=schema)

                ensure_mock.assert_called_once_with("light")
                self.assertTrue(
                    result["previewUrl"].startswith("http://localhost:8502/?")
                )
                self.assertIn("embed_options=light_theme", result["previewUrl"])


if __name__ == "__main__":
    unittest.main()
