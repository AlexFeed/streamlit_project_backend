import json
import os
import shutil
import tempfile
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from threading import RLock
from typing import Any, BinaryIO

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import MetaData, Table, create_engine, event, inspect, select
from sqlalchemy.engine import Engine, URL
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from app.utils.path_utils import resolve_user_item_dir

SQL_CONNECTIONS_DIR = Path("storage/sql_connections")
SQL_CREDENTIALS_KEY_PATH = Path("storage/sql_credentials_encryption.key")
SQL_TIMEOUT_SECONDS = 5
MAX_SQLITE_UPLOAD_BYTES = 100 * 1024 * 1024
TABLE_CACHE_TTL_SECONDS = 300
TABLE_CACHE_MAX_ENTRIES = 256
PREVIEW_CACHE_TTL_SECONDS = 30
PREVIEW_CACHE_MAX_ROWS = 1000
PREVIEW_CACHE_MAX_ENTRIES = 32
PREVIEW_CACHE_MAX_BYTES = 16 * 1024 * 1024

_cache_lock = RLock()
_table_cache: OrderedDict[
    tuple[str, str],
    tuple[float, list[dict[str, str]]],
] = OrderedDict()
_preview_cache: OrderedDict[
    tuple[str, str, str, str],
    tuple[float, Any, int, bool, int],
] = OrderedDict()
_preview_cache_size = 0


class SQLConnectionError(ValueError):
    def __init__(self, message: str, code: str = "sql_query_failed") -> None:
        super().__init__(message)
        self.code = code


class SQLCredentialsConfigurationError(RuntimeError):
    pass


def _classify_sql_error(error: SQLAlchemyError) -> str:
    original_error = getattr(error, "orig", error)
    sqlstate = (
        getattr(original_error, "sqlstate", None)
        or getattr(original_error, "pgcode", None)
    )
    message = str(original_error).lower()
    if sqlstate == "42501" or "permission denied" in message:
        return "sql_permission_denied"
    if (
        sqlstate in {"42P01", "3F000"}
        or "does not exist" in message
        or "undefined table" in message
    ):
        return "sql_table_unavailable"
    if "password authentication failed" in message or "authentication failed" in message:
        return "sql_authentication_failed"
    if isinstance(error, OperationalError):
        return "sql_connection_unavailable"
    return "sql_query_failed"


def _load_or_create_encryption_key() -> bytes:
    key_path = SQL_CREDENTIALS_KEY_PATH
    try:
        return key_path.read_bytes()
    except FileNotFoundError:
        key_path.parent.mkdir(parents=True, exist_ok=True)

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".sql-credentials-key-",
        dir=key_path.parent,
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as temporary_file:
            temporary_file.write(Fernet.generate_key())
            temporary_file.flush()
            os.fsync(temporary_file.fileno())

        try:
            os.link(temporary_path, key_path)
        except FileExistsError:
            pass
        return key_path.read_bytes()
    finally:
        temporary_path.unlink(missing_ok=True)


def _cipher() -> Fernet:
    key = os.getenv("SQL_CREDENTIALS_ENCRYPTION_KEY")
    if not key:
        try:
            key_bytes = _load_or_create_encryption_key()
        except OSError as error:
            raise SQLCredentialsConfigurationError(
                "Could not load or create the persistent SQL credentials encryption key"
            ) from error
    else:
        try:
            key_bytes = key.encode("ascii")
        except UnicodeEncodeError as error:
            raise SQLCredentialsConfigurationError(
                "SQL_CREDENTIALS_ENCRYPTION_KEY is invalid"
            ) from error
    try:
        return Fernet(key_bytes.strip())
    except ValueError as error:
        raise SQLCredentialsConfigurationError(
            "The SQL credentials encryption key is invalid"
        ) from error


def _connection_dir(user_id: str, connection_id: str) -> Path | None:
    return resolve_user_item_dir(SQL_CONNECTIONS_DIR, user_id, connection_id)


def _connection_meta_path(user_id: str, connection_id: str) -> Path | None:
    directory = _connection_dir(user_id, connection_id)
    return directory / "connection.json" if directory else None


def _cached_tables(user_id: str, connection_id: str) -> list[dict[str, str]] | None:
    key = (user_id, connection_id)
    with _cache_lock:
        cached = _table_cache.get(key)
        if cached is None:
            return None
        expires_at, tables = cached
        if expires_at <= time.monotonic():
            del _table_cache[key]
            return None
        _table_cache.move_to_end(key)
        return [dict(table) for table in tables]


def _cache_tables(
    user_id: str,
    connection_id: str,
    tables: list[dict[str, str]],
) -> None:
    key = (user_id, connection_id)
    with _cache_lock:
        _table_cache[key] = (
            time.monotonic() + TABLE_CACHE_TTL_SECONDS,
            [dict(table) for table in tables],
        )
        _table_cache.move_to_end(key)
        while len(_table_cache) > TABLE_CACHE_MAX_ENTRIES:
            _table_cache.popitem(last=False)


def _remove_connection_cache(user_id: str, connection_id: str) -> None:
    global _preview_cache_size
    with _cache_lock:
        _table_cache.pop((user_id, connection_id), None)
        preview_keys = [
            key
            for key in _preview_cache
            if key[0] == user_id and key[1] == connection_id
        ]
        for key in preview_keys:
            cached = _preview_cache.pop(key)
            _preview_cache_size -= cached[4]


def _read_cached_preview(
    key: tuple[str, str, str, str],
    limit: int,
):
    global _preview_cache_size
    with _cache_lock:
        cached = _preview_cache.get(key)
        if cached is None:
            return None
        expires_at, dataframe, cached_limit, is_complete, _size = cached
        if expires_at <= time.monotonic():
            del _preview_cache[key]
            _preview_cache_size -= cached[4]
            return None
        if not is_complete and cached_limit < limit:
            return None
        _preview_cache.move_to_end(key)
        return dataframe.head(limit).copy(deep=True)


def _cache_preview(
    key: tuple[str, str, str, str],
    dataframe: Any,
    limit: int,
) -> None:
    global _preview_cache_size
    size = int(dataframe.memory_usage(index=True, deep=True).sum())
    with _cache_lock:
        previous = _preview_cache.pop(key, None)
        if previous is not None:
            _preview_cache_size -= previous[4]
        if size > PREVIEW_CACHE_MAX_BYTES:
            return

        _preview_cache[key] = (
            time.monotonic() + PREVIEW_CACHE_TTL_SECONDS,
            dataframe.copy(deep=True),
            limit,
            len(dataframe) < limit,
            size,
        )
        _preview_cache_size += size
        _preview_cache.move_to_end(key)
        while (
            len(_preview_cache) > PREVIEW_CACHE_MAX_ENTRIES
            or _preview_cache_size > PREVIEW_CACHE_MAX_BYTES
        ):
            _oldest = _preview_cache.popitem(last=False)
            _preview_cache_size -= _oldest[1][4]


def _build_engine(config: dict[str, Any]) -> Engine:
    dialect = config.get("dialect")
    if dialect == "sqlite":
        database_path = config.get("databasePath")
        if not isinstance(database_path, str) or not database_path:
            raise SQLConnectionError("SQLite database file is missing")
        url = URL.create(
            "sqlite+pysqlite",
            database=str(Path(database_path).resolve()),
        )
        engine = create_engine(
            url,
            connect_args={"timeout": SQL_TIMEOUT_SECONDS},
        )

        @event.listens_for(engine, "connect")
        def _enable_query_only(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA query_only = ON")
            cursor.close()

        return engine

    if dialect != "postgresql":
        raise SQLConnectionError(f"Unsupported SQL dialect: {dialect}")

    required = ("host", "database", "username", "password")
    if any(not isinstance(config.get(field), str) or not config[field] for field in required):
        raise SQLConnectionError("Host, database, username, and password are required")

    try:
        port = int(config.get("port") or 5432)
    except (TypeError, ValueError) as error:
        raise SQLConnectionError("Port must be a number") from error
    if not 1 <= port <= 65535:
        raise SQLConnectionError("Port must be between 1 and 65535")

    url = URL.create(
        "postgresql+psycopg",
        username=config["username"],
        password=config["password"],
        host=config["host"],
        port=port,
        database=config["database"],
        query={"connect_timeout": str(SQL_TIMEOUT_SECONDS)},
    )
    engine = create_engine(url, pool_pre_ping=True)

    @event.listens_for(engine, "connect")
    def _set_read_only(dbapi_connection, _connection_record):
        dbapi_connection.execute("SET default_transaction_read_only = on")

    return engine


def _list_tables(engine: Engine) -> list[dict[str, str]]:
    inspector = inspect(engine)
    schemas = (
        [None]
        if engine.dialect.name == "sqlite"
        else [
            schema
            for schema in inspector.get_schema_names()
            if schema not in {"information_schema", "pg_catalog"}
        ]
    )
    tables = []
    for schema in schemas:
        for table_name in inspector.get_table_names(schema=schema):
            tables.append({"schema": schema or "", "name": table_name})
    return tables


def _read_table(
    config: dict[str, Any],
    schema: str | None,
    table_name: str,
    limit: int | None,
):
    engine = _build_engine(config)
    try:
        with engine.connect() as connection:
            if engine.dialect.name == "postgresql":
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            table = Table(
                table_name,
                MetaData(),
                schema=schema or None,
                autoload_with=connection,
            )
            statement = select(table)
            if limit is not None:
                statement = statement.limit(limit)
            import pandas as pd

            return pd.read_sql_query(statement, connection)
    except SQLAlchemyError as error:
        raise SQLConnectionError(
            "Could not read the selected SQL table",
            code=_classify_sql_error(error),
        ) from error
    finally:
        engine.dispose()


def create_connection(
    user_id: str,
    name: str,
    config: dict[str, Any],
    sqlite_file: BinaryIO | None = None,
) -> dict[str, Any]:
    cipher = _cipher()
    connection_id = str(uuid.uuid4())
    directory = _connection_dir(user_id, connection_id)
    if directory is None:
        raise ValueError("Invalid user identifier")
    directory.mkdir(parents=True, exist_ok=False)

    stored_config = dict(config)
    try:
        if stored_config.get("dialect") == "sqlite":
            if sqlite_file is None:
                raise SQLConnectionError("Select a SQLite database file")
            database_path = directory / "database.sqlite"
            sqlite_file.seek(0)
            total_bytes = 0
            with database_path.open("wb") as target:
                while chunk := sqlite_file.read(1024 * 1024):
                    total_bytes += len(chunk)
                    if total_bytes > MAX_SQLITE_UPLOAD_BYTES:
                        raise SQLConnectionError(
                            "SQLite database files must be 100 MB or smaller"
                        )
                    target.write(chunk)
            with database_path.open("rb") as database:
                if database.read(16) != b"SQLite format 3\x00":
                    raise SQLConnectionError("The uploaded file is not a SQLite database")
            stored_config["databasePath"] = str(database_path.resolve())

        engine = _build_engine(stored_config)
        try:
            with engine.connect() as connection:
                if engine.dialect.name == "postgresql":
                    connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                tables = _list_tables(engine)
        except SQLAlchemyError as error:
            raise SQLConnectionError(
                "Could not connect to the database or list its tables",
                code=_classify_sql_error(error),
            ) from error
        finally:
            engine.dispose()

        encrypted_config = cipher.encrypt(
            json.dumps(stored_config).encode("utf-8")
        ).decode("ascii")
        metadata = {
            "connectionId": connection_id,
            "userId": user_id,
            "name": name.strip() or "SQL connection",
            "dialect": stored_config["dialect"],
            "configEncrypted": encrypted_config,
        }
        meta_path = directory / "connection.json"
        meta_path.write_text(json.dumps(metadata), encoding="utf-8")
        _cache_tables(user_id, connection_id, tables)
        return {
            "connectionId": connection_id,
            "name": metadata["name"],
            "dialect": metadata["dialect"],
            "tables": tables,
        }
    except Exception:
        shutil.rmtree(directory, ignore_errors=True)
        raise


def get_connection(user_id: str, connection_id: str) -> dict[str, Any] | None:
    meta_path = _connection_meta_path(user_id, connection_id)
    if meta_path is None or not meta_path.is_file():
        return None
    try:
        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        encrypted = metadata["configEncrypted"].encode("ascii")
        config = json.loads(_cipher().decrypt(encrypted))
    except (KeyError, ValueError, UnicodeEncodeError, InvalidToken) as error:
        raise SQLConnectionError("Could not read stored SQL connection") from error
    return {**metadata, "config": config}


def read_connection_table(
    user_id: str,
    connection_id: str,
    schema: str | None,
    table_name: str,
    limit: int | None,
):
    connection = get_connection(user_id, connection_id)
    if connection is None:
        raise SQLConnectionError("SQL connection not found")
    if not any(
        table["name"] == table_name and table["schema"] == (schema or "")
        for table in list_tables(user_id, connection_id)
    ):
        raise SQLConnectionError(
            "Selected table is not available on this connection",
            code="sql_table_unavailable",
        )
    if limit is not None and 0 < limit <= PREVIEW_CACHE_MAX_ROWS:
        cache_key = (user_id, connection_id, schema or "", table_name)
        cached_preview = _read_cached_preview(cache_key, limit)
        if cached_preview is not None:
            return cached_preview
        dataframe = _read_table(connection["config"], schema, table_name, limit)
        _cache_preview(cache_key, dataframe, limit)
        return dataframe
    return _read_table(connection["config"], schema, table_name, limit)


def list_tables(user_id: str, connection_id: str) -> list[dict[str, str]]:
    cached_tables = _cached_tables(user_id, connection_id)
    if cached_tables is not None:
        return cached_tables
    connection = get_connection(user_id, connection_id)
    if connection is None:
        raise SQLConnectionError("SQL connection not found")
    engine = _build_engine(connection["config"])
    try:
        tables = _list_tables(engine)
        _cache_tables(user_id, connection_id, tables)
        return tables
    except SQLAlchemyError as error:
        raise SQLConnectionError(
            "Could not list SQL tables",
            code=_classify_sql_error(error),
        ) from error
    finally:
        engine.dispose()


def delete_connection(user_id: str, connection_id: str) -> bool:
    directory = _connection_dir(user_id, connection_id)
    if directory is None or not directory.is_dir():
        return False
    shutil.rmtree(directory)
    _remove_connection_cache(user_id, connection_id)
    return True
