from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from app.services import auth_service, dataset_service, sql_connection_service

router = APIRouter(prefix="/datasets")


class SQLTableSelection(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    schema_name: str | None = Field(default=None, alias="schema")
    table: str = Field(min_length=1, max_length=256)


@router.post("/sql/connections")
def create_sql_connection(
    current_user: Annotated[
        auth_service.User,
        Depends(auth_service.get_current_active_user),
    ],
    dialect: Annotated[str, Form()],
    name: Annotated[str, Form(min_length=1, max_length=100)],
    host: Annotated[str | None, Form()] = None,
    port: Annotated[str | None, Form()] = None,
    database: Annotated[str | None, Form()] = None,
    username: Annotated[str | None, Form()] = None,
    password: Annotated[str | None, Form()] = None,
    database_file: Annotated[UploadFile | None, File()] = None,
):
    config = {
        "dialect": dialect,
        "host": host,
        "port": port,
        "database": database,
        "username": username,
        "password": password,
    }
    try:
        return sql_connection_service.create_connection(
            user_id=current_user.id,
            name=name,
            config=config,
            sqlite_file=database_file.file if database_file else None,
        )
    except sql_connection_service.SQLConnectionError as error:
        raise HTTPException(
            status_code=400,
            detail={"code": error.code},
        ) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except sql_connection_service.SQLCredentialsConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.get("/sql/connections/{connection_id}/tables")
def get_sql_connection_tables(
    connection_id: str,
    current_user: Annotated[
        auth_service.User,
        Depends(auth_service.get_current_active_user),
    ],
):
    try:
        return {
            "tables": sql_connection_service.list_tables(
                current_user.id,
                connection_id,
            )
        }
    except sql_connection_service.SQLCredentialsConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except sql_connection_service.SQLConnectionNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail={"code": error.code},
        ) from error
    except sql_connection_service.SQLConnectionError as error:
        raise HTTPException(
            status_code=400,
            detail={"code": error.code},
        ) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/sql/connections/{connection_id}/preview")
def preview_sql_table(
    connection_id: str,
    payload: SQLTableSelection,
    current_user: Annotated[
        auth_service.User,
        Depends(auth_service.get_current_active_user),
    ],
):
    try:
        return dataset_service.preview_sql_table(
            current_user.id,
            connection_id,
            payload.schema_name,
            payload.table,
        )
    except sql_connection_service.SQLCredentialsConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except sql_connection_service.SQLConnectionNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail={"code": error.code},
        ) from error
    except sql_connection_service.SQLConnectionError as error:
        raise HTTPException(
            status_code=400,
            detail={"code": error.code},
        ) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/sql/connections/{connection_id}/datasets")
def create_sql_dataset(
    connection_id: str,
    payload: SQLTableSelection,
    current_user: Annotated[
        auth_service.User,
        Depends(auth_service.get_current_active_user),
    ],
):
    try:
        return dataset_service.create_sql_dataset(
            current_user.id,
            connection_id,
            payload.schema_name,
            payload.table,
        )
    except sql_connection_service.SQLConnectionNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail={"code": error.code},
        ) from error
    except sql_connection_service.SQLConnectionError as error:
        raise HTTPException(
            status_code=400,
            detail={"code": error.code},
        ) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except sql_connection_service.SQLCredentialsConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.delete("/sql/connections/{connection_id}")
def delete_sql_connection(
    connection_id: str,
    current_user: Annotated[
        auth_service.User,
        Depends(auth_service.get_current_active_user),
    ],
):
    try:
        deleted = dataset_service.delete_sql_connection(current_user.id, connection_id)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if not deleted:
        raise HTTPException(status_code=404, detail="SQL connection not found")
    return {"deleted": True}


# CRUD REQUESTS FOR WORKING WITH DATASETS
@router.post("/upload")
def upload_dataset(
        current_user: Annotated[auth_service.User, Depends(auth_service.get_current_active_user)],
        dataset: UploadFile = File(...),
        name: Annotated[str | None, Form()] = None,
        delimiter: Annotated[str | None, Form()] = None,
        encoding: Annotated[str | None, Form()] = None,
        sheet_name: Annotated[str | None, Form(alias="sheetName")] = None,
):
    try:
        return dataset_service.save_dataset(
            user_id=current_user.id,
            file=dataset,
            custom_name=name,
            delimiter=delimiter,
            encoding=encoding,
            sheet_name=sheet_name,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except Exception as error:
        raise HTTPException(status_code=500, detail=f"Failed to save dataset: {error}") from error


@router.get("/{dataset_id}")
def get_dataset(
        dataset_id: str,
        current_user: Annotated[
            auth_service.User,
            Depends(auth_service.get_current_active_user),
        ],
):
    meta = dataset_service.get_dataset_meta(current_user.id, dataset_id)

    if not meta:
        raise HTTPException(status_code=404, detail="Dataset not found")

    return meta


@router.get("/{dataset_id}/preview")
def get_dataset_preview(
        dataset_id: str,
        current_user: Annotated[
            auth_service.User,
            Depends(auth_service.get_current_active_user),
        ],
        limit: int = Query(default=10000, ge=1, le=10000),
):
    try:
        preview = dataset_service.get_dataset_preview(
            current_user.id,
            dataset_id,
            limit,
        )
    except sql_connection_service.SQLCredentialsConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    if not preview:
        raise HTTPException(status_code=404, detail="Dataset not found")

    return preview


@router.delete("/{dataset_id}")
def delete_dataset(
        dataset_id: str,
        current_user: Annotated[
            auth_service.User,
            Depends(auth_service.get_current_active_user),
        ],
):
    deleted = dataset_service.delete_dataset(current_user.id, dataset_id)

    if not deleted:
        raise HTTPException(status_code=404, detail="Dataset not found")

    return {"deleted": True}

# Load all sheets from an Excel file
@router.post("/inspect-sheets", dependencies=[Depends(auth_service.get_current_active_user)])
def inspect_sheets(
        file: UploadFile = File(...)
):
    try:
        sheets = dataset_service.inspect_excel_sheets(file)
        return {"sheets": sheets}
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except Exception as error:
        raise HTTPException(status_code=500, detail=f"Failed to read Excel workbook: {error}") from error
