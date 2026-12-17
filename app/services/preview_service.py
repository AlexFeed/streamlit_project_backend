import hashlib
import os
import shutil
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any
from urllib.parse import urlencode

from app.domain.datasets import dataset_registry
from app.schemas.dashboard import DashboardSchema, validate_dashboard_schema
from app.services.dataset_service import get_dataset_meta, get_dataset_path
from app.services.preview_runtime_service import preview_runtime_service
from app.services import dataset_service


class PreviewNotFoundError(ValueError):
    """Raised when a preview session does not exist or has expired."""


PREVIEW_DATA_DIR = Path("storage/remote_data_snapshots")
SQL_PREVIEW_CACHE_TTL_SECONDS = 300
SQL_PREVIEW_CACHE_MAX_BYTES = 512 * 1024 * 1024


class PreviewService:
    def __init__(
        self,
        ttl_seconds: int | None = None,
        public_url: str | None = None,
    ):
        self._sessions: dict[str, dict[str, Any]] = {}
        self._lock = RLock()
        self._ttl_seconds = ttl_seconds or int(
            os.getenv("PREVIEW_SESSION_TTL_SECONDS", "1800")
        )
        self._public_url = (
            public_url or os.getenv("PREVIEW_PUBLIC_URL", "http://localhost:8501")
        ).rstrip("/")
        dark_port = os.getenv("PREVIEW_PORT", "8501")
        light_port = os.getenv("PREVIEW_LIGHT_PORT", "8502")
        default_light_url = (
            self._public_url.replace(f":{dark_port}", f":{light_port}")
            if f":{dark_port}" in self._public_url
            else "http://localhost:8502"
        )
        self._light_public_url = (
            os.getenv("PREVIEW_LIGHT_PUBLIC_URL", default_light_url)
        ).rstrip("/")
        self._sql_cache_ttl_seconds = max(
            0,
            int(
                os.getenv(
                    "SQL_PREVIEW_CACHE_TTL_SECONDS",
                    str(SQL_PREVIEW_CACHE_TTL_SECONDS),
                )
            ),
        )

    def create_preview(
        self,
        user_id: str,
        schema: DashboardSchema | dict,
    ) -> dict:
        validated_schema = validate_dashboard_schema(schema)
        session_id = str(uuid.uuid4())
        datasets_paths, snapshot_dir = self._resolve_datasets_paths(
            user_id,
            validated_schema,
            session_id,
        )
        now = datetime.now(UTC).isoformat()

        with self._lock:
            self._cleanup_expired()
            self._sessions[session_id] = {
                "userId": user_id,
                "schema": validated_schema,
                "datasetsPaths": datasets_paths,
                "snapshotDir": str(snapshot_dir) if snapshot_dir else None,
                "createdAt": now,
                "updatedAt": now,
                "revision": 1,
                "expiresAtMonotonic": time.monotonic() + self._ttl_seconds,
            }
            return self._build_client_response(session_id)

    def update_preview(
        self,
        session_id: str,
        user_id: str,
        schema: DashboardSchema | dict,
    ) -> dict:
        validated_schema = validate_dashboard_schema(schema)

        with self._lock:
            self._cleanup_expired()
            self._get_owned_session(session_id, user_id)

        datasets_paths, snapshot_dir = self._resolve_datasets_paths(
            user_id,
            validated_schema,
            session_id,
        )

        previous_snapshot_dir = None
        try:
            with self._lock:
                self._cleanup_expired()
                session = self._get_owned_session(session_id, user_id)
                previous_snapshot_dir = session.get("snapshotDir")

                session.update(
                    {
                        "schema": validated_schema,
                        "datasetsPaths": datasets_paths,
                        "snapshotDir": str(snapshot_dir) if snapshot_dir else None,
                        "updatedAt": datetime.now(UTC).isoformat(),
                        "revision": session["revision"] + 1,
                        "expiresAtMonotonic": time.monotonic() + self._ttl_seconds,
                    }
                )
                response = self._build_client_response(session_id)
        except Exception:
            if snapshot_dir:
                shutil.rmtree(snapshot_dir, ignore_errors=True)
            raise

        if previous_snapshot_dir:
            shutil.rmtree(previous_snapshot_dir, ignore_errors=True)

        return response

    def get_preview(self, session_id: str) -> dict:
        with self._lock:
            self._cleanup_expired()
            session = self._sessions.get(session_id)

            if not session:
                raise PreviewNotFoundError("Preview not found or expired")

            session["expiresAtMonotonic"] = time.monotonic() + self._ttl_seconds

            return {
                "schema": session["schema"],
                "datasetsPaths": session["datasetsPaths"],
                "revision": session["revision"],
                "updatedAt": session["updatedAt"],
            }

    def delete_preview(self, session_id: str, user_id: str) -> dict:
        with self._lock:
            self._cleanup_expired()
            self._get_owned_session(session_id, user_id)
            snapshot_dir = self._sessions[session_id].get("snapshotDir")
            del self._sessions[session_id]

        if snapshot_dir:
            shutil.rmtree(snapshot_dir, ignore_errors=True)
        return {"deleted": True}

    def _get_owned_session(self, session_id: str, user_id: str) -> dict:
        session = self._sessions.get(session_id)

        if not session:
            raise PreviewNotFoundError("Preview not found or expired")
        if session["userId"] != user_id:
            raise PermissionError("Preview belongs to another user")

        return session

    def _get_dataset_path_or_raise(self, user_id: str, dataset_id: str) -> Path:
        if not dataset_id:
            raise ValueError("datasetId is required")

        dataset_path = get_dataset_path(user_id, dataset_id)
        if not dataset_path:
            raise ValueError(f"Dataset '{dataset_id}' not found")

        return dataset_path

    def _snapshot_cache_path(self, user_id: str, dataset_id: str) -> Path:
        cache_key = hashlib.sha256(f"{user_id}:{dataset_id}".encode()).hexdigest()
        return PREVIEW_DATA_DIR / "cache" / f"{cache_key}.csv"

    def invalidate_dataset_snapshot(self, user_id: str, dataset_id: str) -> None:
        cache_path = self._snapshot_cache_path(user_id, dataset_id)
        try:
            cache_path.unlink(missing_ok=True)
        except OSError:
            pass

    def _active_dataset_paths(self) -> set[Path]:
        with self._lock:
            self._cleanup_expired()
            return {
                Path(path).resolve()
                for session in self._sessions.values()
                for path in session.get("datasetsPaths", {}).values()
            }

    def _cleanup_snapshot_cache(self, cache_dir: Path) -> None:
        now = time.time()
        active_paths = self._active_dataset_paths()
        cache_files = []
        total_size = 0
        for path in cache_dir.glob("*.csv"):
            if path.name.startswith(".preview-snapshot-"):
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            is_active = path.resolve() in active_paths
            if not is_active and now - stat.st_mtime > self._sql_cache_ttl_seconds:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    continue
                continue
            if not is_active:
                cache_files.append((path, stat.st_mtime, stat.st_size))
            total_size += stat.st_size

        for path, _modified_at, size in sorted(cache_files, key=lambda item: item[1]):
            if total_size <= SQL_PREVIEW_CACHE_MAX_BYTES:
                break
            try:
                path.unlink(missing_ok=True)
            except OSError:
                continue
            total_size -= size

    def _get_or_create_snapshot(
        self,
        user_id: str,
        dataset_id: str,
        dataset_meta: dict,
        session_id: str,
        fallback_dir: Path | None,
    ) -> tuple[Path, Path | None]:
        cache_path = self._snapshot_cache_path(user_id, dataset_id)
        cache_dir = cache_path.parent
        cache_dir.mkdir(parents=True, exist_ok=True)
        self._cleanup_snapshot_cache(cache_dir)
        try:
            if (
                self._sql_cache_ttl_seconds > 0
                and cache_path.is_file()
                and time.time() - cache_path.stat().st_mtime
                <= self._sql_cache_ttl_seconds
            ):
                return cache_path, None
        except OSError:
            pass

        dataframe = dataset_service.get_dataset_dataframe(
            user_id,
            dataset_id,
            meta=dataset_meta,
        )
        if dataframe is None:
            raise ValueError(f"Dataset '{dataset_id}' not found")

        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="",
                suffix=".csv",
                prefix=".preview-snapshot-",
                dir=cache_dir,
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
            dataframe.to_csv(temporary_path, index=False)
            file_size = temporary_path.stat().st_size
            if (
                self._sql_cache_ttl_seconds > 0
                and file_size <= SQL_PREVIEW_CACHE_MAX_BYTES
            ):
                os.replace(temporary_path, cache_path)
                temporary_path = None
                self._cleanup_snapshot_cache(cache_dir)
                return cache_path, None
            snapshot_dir = fallback_dir or Path(
                tempfile.mkdtemp(
                    prefix=f"{session_id}-",
                    dir=PREVIEW_DATA_DIR,
                )
            )
            snapshot_path = snapshot_dir / f"{dataset_id}.csv"
            os.replace(temporary_path, snapshot_path)
            temporary_path = None
            return snapshot_path, snapshot_dir
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def _resolve_datasets_paths(
        self,
        user_id: str,
        validated_schema: dict,
        session_id: str,
    ) -> tuple[dict[str, str], Path | None]:
        data_sources = validated_schema.get("dataSources") or []
        if not data_sources:
            raise ValueError("dataSources are required")

        datasets_paths: dict[str, str] = {}
        snapshot_dir = None
        try:
            for ds in data_sources:
                ds_id = ds.get("datasetId")
                if not ds_id:
                    raise ValueError("datasetId is required for each dataSource")
                dataset_meta = get_dataset_meta(user_id, ds_id)
                dataset_cls = dataset_registry.resolve(
                    format_name=(dataset_meta or {}).get("format") or ds.get("format"),
                    filename=(dataset_meta or {}).get("name") or ds.get("name"),
                )
                if dataset_cls.export_as_csv_snapshot:
                    if not dataset_meta:
                        raise ValueError(f"Dataset '{ds_id}' not found")
                    PREVIEW_DATA_DIR.mkdir(parents=True, exist_ok=True)
                    snapshot_path, fallback_dir = self._get_or_create_snapshot(
                        user_id,
                        ds_id,
                        dataset_meta,
                        session_id,
                        snapshot_dir,
                    )
                    if fallback_dir is not None:
                        snapshot_dir = fallback_dir
                    datasets_paths[ds_id] = str(snapshot_path.resolve())
                    snapshot_source = dataset_cls.build_export_source(
                        {**ds, "name": snapshot_path.name}
                    )
                    if "type" in ds:
                        snapshot_source["type"] = ds["type"]
                    if "fields" in ds:
                        snapshot_source["fields"] = ds["fields"]
                    ds.clear()
                    ds.update(snapshot_source)
                    continue
                if not dataset_cls.is_file_based:
                    if not dataset_meta:
                        raise ValueError(f"Dataset '{ds_id}' not found")
                    continue
                path = self._get_dataset_path_or_raise(user_id, ds_id)
                datasets_paths[ds_id] = str(path.resolve())

            return datasets_paths, snapshot_dir
        except Exception:
            if snapshot_dir:
                shutil.rmtree(snapshot_dir, ignore_errors=True)
            raise

    def _cleanup_expired(self) -> None:
        now = time.monotonic()
        expired_ids = [
            session_id
            for session_id, session in self._sessions.items()
            if session["expiresAtMonotonic"] <= now
        ]

        for session_id in expired_ids:
            session = self._sessions.pop(session_id)
            snapshot_dir = session.get("snapshotDir")
            if snapshot_dir:
                shutil.rmtree(snapshot_dir, ignore_errors=True)

    def _build_client_response(self, session_id: str) -> dict:
        session = self._sessions[session_id]
        theme = str(session.get("schema", {}).get("dashboard", {}).get("theme", "dark"))
        if theme == "light" and preview_runtime_service.is_running("dark"):
            preview_runtime_service.ensure_started("light")
        query = urlencode(
            {
                "session_id": session_id,
                "revision": session["revision"],
                "embed": "true",
                "embed_options": "light_theme" if theme == "light" else "dark_theme",
            }
        )

        base_url = self._light_public_url if theme == "light" else self._public_url
        return {
            "sessionId": session_id,
            "previewUrl": f"{base_url}/?{query}",
            "revision": session["revision"],
            "expiresIn": self._ttl_seconds,
        }


preview_service = PreviewService()
