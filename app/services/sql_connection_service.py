import ipaddress
import json
import os
import shutil
import socket
import tempfile
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from threading import RLock
from typing import Any, BinaryIO

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Connection, Engine, URL
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.pool import NullPool

from app.utils.path_utils import resolve_user_item_dir

SQL_CONNECTIONS_DIR = Path("storage/sql_connections")
SQL_CREDENTIALS_KEY_PATH = Path("storage/sql_credentials_encryption.key")
SQL_TIMEOUT_SECONDS = 5
SQL_STATEMENT_TIMEOUT_MS = 30_000
SQL_MAX_TABLE_ROWS = 200_000
MAX_SQLITE_UPLOAD_BYTES = 100 * 1024 * 1024
TABLES_LIST_CACHE_TTL_SECONDS = 300
TABLES_LIST_CACHE_MAX_ENTRIES = 256
TABLE_PREVIEW_CACHE_TTL_SECONDS = 300
TABLE_PREVIEW_CACHE_MAX_ROWS = 1000
TABLE_PREVIEW_CACHE_MAX_ENTRIES = 32
TABLE_PREVIEW_CACHE_MAX_BYTES = 16 * 1024 * 1024

_cache_lock = RLock()
_tables_list_cache: OrderedDict[
    tuple[str, str],
    tuple[float, list[dict[str, str]]],
] = OrderedDict()
_table_preview_cache: OrderedDict[
    tuple[str, str, str, str],
    tuple[float, Any, int, bool, int],
] = OrderedDict()
_table_preview_cache_size = 0


class SQLConnectionError(ValueError):
    def __init__(self, message: str, code: str = "sql_query_failed") -> None:
        super().__init__(message)
        self.code = code


class SQLConnectionNotFoundError(SQLConnectionError):
    pass


class SQLCredentialsConfigurationError(RuntimeError):
    pass


def _classify_sql_error(error: SQLAlchemyError) -> str:
    original_error = getattr(error, "orig", error)
    sqlstate = getattr(original_error, "sqlstate", None) or getattr(
        original_error, "pgcode", None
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
    if (
        "password authentication failed" in message
        or "authentication failed" in message
    ):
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
        cached = _tables_list_cache.get(key)
        if cached is None:
            return None
        expires_at, tables = cached
        if expires_at <= time.monotonic():
            del _tables_list_cache[key]
            return None
        _tables_list_cache.move_to_end(key)
        return [dict(table) for table in tables]


def _cache_tables(
    user_id: str,
    connection_id: str,
    tables: list[dict[str, str]],
) -> None:
    key = (user_id, connection_id)
    with _cache_lock:
        _tables_list_cache[key] = (
            time.monotonic() + TABLES_LIST_CACHE_TTL_SECONDS,
            [dict(table) for table in tables],
        )
        _tables_list_cache.move_to_end(key)
        while len(_tables_list_cache) > TABLES_LIST_CACHE_MAX_ENTRIES:
            _tables_list_cache.popitem(last=False)


def _remove_connection_cache(user_id: str, connection_id: str) -> None:
    global _table_preview_cache_size
    with _cache_lock:
        _tables_list_cache.pop((user_id, connection_id), None)
        preview_keys = [
            key
            for key in _table_preview_cache
            if key[0] == user_id and key[1] == connection_id
        ]
        for key in preview_keys:
            cached = _table_preview_cache.pop(key)
            _table_preview_cache_size -= cached[4]


def _read_cached_preview(
    key: tuple[str, str, str, str],
    limit: int,
):
    global _table_preview_cache_size
    with _cache_lock:
        cached = _table_preview_cache.get(key)
        if cached is None:
            return None
        expires_at, dataframe, cached_limit, is_complete, _size = cached
        if expires_at <= time.monotonic():
            del _table_preview_cache[key]
            _table_preview_cache_size -= cached[4]
            return None
        if not is_complete and cached_limit < limit:
            return None
        _table_preview_cache.move_to_end(key)
        return dataframe.head(limit).copy(deep=True)


def _cache_preview(
    key: tuple[str, str, str, str],
    dataframe: Any,
    limit: int,
) -> None:
    global _table_preview_cache_size
    size = int(dataframe.memory_usage(index=True, deep=True).sum())
    with _cache_lock:
        previous = _table_preview_cache.pop(key, None)
        if previous is not None:
            _table_preview_cache_size -= previous[4]
        if size > TABLE_PREVIEW_CACHE_MAX_BYTES:
            return

        _table_preview_cache[key] = (
            time.monotonic() + TABLE_PREVIEW_CACHE_TTL_SECONDS,
            dataframe.copy(deep=True),
            limit,
            len(dataframe) < limit,
            size,
        )
        _table_preview_cache_size += size
        _table_preview_cache.move_to_end(key)
        while (
            len(_table_preview_cache) > TABLE_PREVIEW_CACHE_MAX_ENTRIES
            or _table_preview_cache_size > TABLE_PREVIEW_CACHE_MAX_BYTES
        ):
            _oldest = _table_preview_cache.popitem(last=False)
            _table_preview_cache_size -= _oldest[1][4]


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
            poolclass=NullPool,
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
    if any(
        not isinstance(config.get(field), str) or not config[field]
        for field in required
    ):
        raise SQLConnectionError("Host, database, username, and password are required")

    try:
        port = int(config.get("port") or 5432)
    except (TypeError, ValueError) as error:
        raise SQLConnectionError("Port must be a number") from error
    if not 1 <= port <= 65535:
        raise SQLConnectionError("Port must be between 1 and 65535")

    _validate_postgres_host(config["host"], port)

    url = URL.create(
        "postgresql+psycopg",
        username=config["username"],
        password=config["password"],
        host=config["host"],
        port=port,
        database=config["database"],
        query={
            "connect_timeout": str(SQL_TIMEOUT_SECONDS),
            "options": (
                "-c default_transaction_read_only=on "
                f"-c statement_timeout={SQL_STATEMENT_TIMEOUT_MS}"
            ),
        },
    )
    return create_engine(url, poolclass=NullPool)


def _allow_private_sql_hosts() -> bool:
    return os.getenv("ALLOW_PRIVATE_SQL_HOSTS", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }


def _is_disallowed_ip(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> bool:
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return not address.is_global or address.is_multicast


def _validate_postgres_host(host: str, port: int) -> None:
    if _allow_private_sql_hosts():
        return
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        ip = None

    if ip is not None:
        if _is_disallowed_ip(ip):
            raise SQLConnectionError(
                "Host is not allowed",
                code="sql_connection_unavailable",
            )
        return

    try:
        addr_infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        raise SQLConnectionError(
            "Could not resolve database host",
            code="sql_connection_unavailable",
        ) from error

    for _family, _socktype, _proto, _canonname, sockaddr in addr_infos:
        resolved_ip = ipaddress.ip_address(sockaddr[0])
        if _is_disallowed_ip(resolved_ip):
            raise SQLConnectionError(
                "Host is not allowed",
                code="sql_connection_unavailable",
            )


def _max_table_rows() -> int:
    raw = os.getenv("SQL_MAX_TABLE_ROWS")
    if not raw:
        return SQL_MAX_TABLE_ROWS
    try:
        parsed = int(raw)
    except ValueError:
        return SQL_MAX_TABLE_ROWS
    return max(1, parsed)


_POSTGRES_LIST_TABLES_QUERY = text(
    """
    SELECT n.nspname AS schema_name, c.relname AS table_name
    FROM pg_catalog.pg_class AS c
    JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
    WHERE c.relkind IN ('r', 'p')
      AND n.nspname <> 'information_schema'
      AND n.nspname NOT LIKE 'pg_%'
      AND has_schema_privilege(n.oid, 'USAGE')
      AND has_table_privilege(c.oid, 'SELECT')
    ORDER BY n.nspname, c.relname
    """
)


def _list_tables(connection: Connection) -> list[dict[str, str]]:
    if connection.dialect.name == "postgresql":
        # Single catalog query avoids N+1 per-schema round-trips (important on hosted Postgres like Supabase)
        rows = connection.execute(_POSTGRES_LIST_TABLES_QUERY).fetchall()
        return [
            {"schema": str(schema_name or ""), "name": str(table_name)}
            for schema_name, table_name in rows
        ]

    inspector = inspect(connection)
    schemas = (
        [None]
        if connection.dialect.name == "sqlite"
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


def _read_table_from_connection(
    connection: Connection,
    schema: str | None,
    table_name: str,
    limit: int | None,
):
    preparer = connection.dialect.identifier_preparer
    quoted_table = preparer.quote_identifier(table_name)
    qualified_name = (
        f"{preparer.quote_identifier(schema)}.{quoted_table}"
        if schema
        else quoted_table
    )
    max_rows: int | None = None
    if limit is not None:
        row_limit = limit
    else:
        max_rows = _max_table_rows()
        row_limit = max_rows + 1
    # Direct quoted SELECT avoids SQLAlchemy Table(autoload_with=...) catalog reflection round-trips;
    # table_name and schema are already validated against the connection's table list.
    statement = text(f"SELECT * FROM {qualified_name} LIMIT :row_limit")
    import pandas as pd

    dataframe = pd.read_sql_query(
        statement,
        connection,
        params={"row_limit": row_limit},
    )
    if max_rows is not None and len(dataframe) > max_rows:
        raise SQLConnectionError(
            f"SQL table exceeds the maximum supported size of {max_rows} rows",
            code="sql_query_failed",
        )
    return dataframe


def _read_table(
    config: dict[str, Any],
    schema: str | None,
    table_name: str,
    limit: int | None,
):
    engine = _build_engine(config)
    try:
        with engine.connect() as connection:
            return _read_table_from_connection(connection, schema, table_name, limit)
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
                    raise SQLConnectionError(
                        "The uploaded file is not a SQLite database"
                    )
            stored_config["databasePath"] = str(database_path.resolve())

        engine = _build_engine(stored_config)
        try:
            with engine.connect() as connection:
                tables = _list_tables(connection)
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


def _table_exists(
    tables: list[dict[str, str]],
    schema: str | None,
    table_name: str,
) -> bool:
    return any(
        table["name"] == table_name and table["schema"] == (schema or "")
        for table in tables
    )


def read_connection_table(
    user_id: str,
    connection_id: str,
    schema: str | None,
    table_name: str,
    limit: int | None,
):
    cacheable_preview = limit is not None and 0 < limit <= TABLE_PREVIEW_CACHE_MAX_ROWS
    cache_key = (user_id, connection_id, schema or "", table_name)

    cached_tables = _cached_tables(user_id, connection_id)
    if cached_tables is not None:
        if not _table_exists(cached_tables, schema, table_name):
            raise SQLConnectionError(
                "Selected table is not available on this connection",
                code="sql_table_unavailable",
            )
        if cacheable_preview and limit is not None:
            cached_preview = _read_cached_preview(cache_key, limit)
            if cached_preview is not None:
                return cached_preview
        connection = get_connection(user_id, connection_id)
        if connection is None:
            raise SQLConnectionNotFoundError("SQL connection not found")
        dataframe = _read_table(connection["config"], schema, table_name, limit)
        if cacheable_preview and limit is not None:
            _cache_preview(cache_key, dataframe, limit)
        return dataframe

    connection = get_connection(user_id, connection_id)
    if connection is None:
        raise SQLConnectionNotFoundError("SQL connection not found")

    engine = _build_engine(connection["config"])
    try:
        with engine.connect() as db_connection:
            try:
                tables = _list_tables(db_connection)
            except SQLAlchemyError as error:
                raise SQLConnectionError(
                    "Could not list SQL tables",
                    code=_classify_sql_error(error),
                ) from error
            _cache_tables(user_id, connection_id, tables)
            if not _table_exists(tables, schema, table_name):
                raise SQLConnectionError(
                    "Selected table is not available on this connection",
                    code="sql_table_unavailable",
                )
            if cacheable_preview and limit is not None:
                cached_preview = _read_cached_preview(cache_key, limit)
                if cached_preview is not None:
                    return cached_preview
            dataframe = _read_table_from_connection(
                db_connection,
                schema,
                table_name,
                limit,
            )
            if cacheable_preview and limit is not None:
                _cache_preview(cache_key, dataframe, limit)
            return dataframe
    except SQLAlchemyError as error:
        raise SQLConnectionError(
            "Could not read the selected SQL table",
            code=_classify_sql_error(error),
        ) from error
    finally:
        engine.dispose()


def list_tables(user_id: str, connection_id: str) -> list[dict[str, str]]:
    cached_tables = _cached_tables(user_id, connection_id)
    if cached_tables is not None:
        return cached_tables
    connection_record = get_connection(user_id, connection_id)
    if connection_record is None:
        raise SQLConnectionNotFoundError("SQL connection not found")
    engine = _build_engine(connection_record["config"])
    try:
        with engine.connect() as db_connection:
            tables = _list_tables(db_connection)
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
