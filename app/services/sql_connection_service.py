import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Any, BinaryIO

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import MetaData, Table, create_engine, event, inspect, select
from sqlalchemy.engine import Engine, URL
from sqlalchemy.exc import SQLAlchemyError

from app.utils.path_utils import resolve_user_item_dir

SQL_CONNECTIONS_DIR = Path("storage/sql_connections")
SQL_TIMEOUT_SECONDS = 5
MAX_SQLITE_UPLOAD_BYTES = 100 * 1024 * 1024


class SQLConnectionError(ValueError):
    pass


class SQLCredentialsConfigurationError(RuntimeError):
    pass


def _cipher() -> Fernet:
    key = os.getenv("SQL_CREDENTIALS_ENCRYPTION_KEY")
    if not key:
        raise SQLCredentialsConfigurationError(
            "SQL_CREDENTIALS_ENCRYPTION_KEY must be configured to use SQL sources"
        )
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as error:
        raise SQLCredentialsConfigurationError(
            "SQL_CREDENTIALS_ENCRYPTION_KEY is invalid"
        ) from error


def _connection_dir(user_id: str, connection_id: str) -> Path | None:
    return resolve_user_item_dir(SQL_CONNECTIONS_DIR, user_id, connection_id)


def _connection_meta_path(user_id: str, connection_id: str) -> Path | None:
    directory = _connection_dir(user_id, connection_id)
    return directory / "connection.json" if directory else None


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
            f"Could not read SQL table ({type(error).__name__})"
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
                f"Could not connect to SQL database ({type(error).__name__})"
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
        raise SQLConnectionError("Selected table is not available on this connection")
    return _read_table(connection["config"], schema, table_name, limit)


def list_tables(user_id: str, connection_id: str) -> list[dict[str, str]]:
    connection = get_connection(user_id, connection_id)
    if connection is None:
        raise SQLConnectionError("SQL connection not found")
    engine = _build_engine(connection["config"])
    try:
        return _list_tables(engine)
    except SQLAlchemyError as error:
        raise SQLConnectionError(
            f"Could not list SQL tables ({type(error).__name__})"
        ) from error
    finally:
        engine.dispose()


def delete_connection(user_id: str, connection_id: str) -> bool:
    directory = _connection_dir(user_id, connection_id)
    if directory is None or not directory.is_dir():
        return False
    shutil.rmtree(directory)
    return True
