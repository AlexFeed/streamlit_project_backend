import json
import re
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import UploadFile

from app.domain.datasets import (
    ExcelDataset,
    dataset_registry,
    infer_field_type,
)
from app.utils.path_utils import is_safe_path_segment, resolve_user_item_dir

# Upload a dataset to the backend and extract metadata (column names)

DATASETS_DIR = Path("storage/datasets")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _resolve_dataset_dir(user_id: str, dataset_id: str) -> Path | None:
    return resolve_user_item_dir(DATASETS_DIR, user_id, dataset_id)


def _dataset_dir(user_id: str, dataset_id: str) -> Path:
    dataset_dir = _resolve_dataset_dir(user_id, dataset_id)
    if dataset_dir is None:
        raise ValueError("Invalid dataset identifier")
    return dataset_dir


def _data_file_path(user_id: str, dataset_id: str, filename: str = "data.csv") -> Path:
    if not is_safe_path_segment(filename):
        raise ValueError("Invalid dataset filename")
    return _dataset_dir(user_id, dataset_id) / filename


def _meta_file_path(user_id: str, dataset_id: str) -> Path:
    return _dataset_dir(user_id, dataset_id) / "meta.json"


def save_dataset(
    user_id: str,
    file: UploadFile,
    custom_name: str | None = None,
    delimiter: str | None = None,
    encoding: str | None = None,
    sheet_name: str | None = None,
) -> dict:
    dataset_id = str(uuid.uuid4())

    # Create a new folder for the dataset
    dataset_dir = _dataset_dir(user_id, dataset_id)

    # Extract the file extension from the original filename
    original_filename = file.filename or "data.csv"
    ext = Path(original_filename).suffix.lower() or ".csv"

    # Take the user-provided dataset name and sanitize invalid characters
    raw_name = (
        custom_name.strip()
        if custom_name and custom_name.strip()
        else Path(original_filename).stem
    )
    clean_name = re.sub(r'[\\/*?:"<>|]', "_", raw_name).strip() or "dataset"
    file_name = f"{clean_name}{ext}"

    # Get paths to the data file and metadata file via helpers
    data_path = _data_file_path(user_id, dataset_id, file_name)
    meta_path = _meta_file_path(user_id, dataset_id)

    try:
        dataset_dir.mkdir(parents=True, exist_ok=True)

        # Save the physical file to disk
        with data_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        dataset = dataset_registry.open(
            path=data_path,
            delimiter=delimiter,
            encoding=encoding,
            sheet_name=sheet_name,
        )
        # Compute options, columns, and types once on save
        resolved_options, fields, field_types = dataset.inspect(sample_rows=100)
    except Exception as error:
        shutil.rmtree(dataset_dir, ignore_errors=True)
        raise ValueError(f"Failed to read file structure: {error}") from error

    # Dataset schema metadata
    meta = {
        "delimiter": None,
        "encoding": None,
        "sheetName": None,
        **resolved_options,
        "datasetId": dataset_id,
        "userId": user_id,
        "name": file_name,
        "format": dataset.format_name,
        "fields": fields,
        "fieldTypes": field_types,
        "size": data_path.stat().st_size,
        "createdAt": _now(),
    }

    with meta_path.open("w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    return meta


def get_dataset_meta(user_id: str, dataset_id: str) -> dict | None:
    dataset_dir = _resolve_dataset_dir(user_id, dataset_id)
    if dataset_dir is None:
        return None
    path = dataset_dir / "meta.json"

    if not path.exists():
        return None

    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def get_dataset_path(user_id: str, dataset_id: str) -> Path | None:
    dataset_dir = _resolve_dataset_dir(user_id, dataset_id)
    if dataset_dir is None:
        return None

    meta = get_dataset_meta(user_id, dataset_id)
    if meta:
        file_name = meta.get("name") or meta.get("storedName")
        if isinstance(file_name, str) and is_safe_path_segment(file_name):
            path = dataset_dir / file_name
            if path.exists():
                return path

    fallback_csv = dataset_dir / "data.csv"
    if fallback_csv.exists():
        return fallback_csv

    return None


def get_dataset_preview(
    user_id: str,
    dataset_id: str,
    limit: int = 10000,
) -> dict | None:
    meta = get_dataset_meta(user_id, dataset_id)
    path = get_dataset_path(user_id, dataset_id)

    dataset_cls = dataset_registry.resolve(
        format_name=(meta or {}).get("format"),
        filename=path or (meta or {}).get("name"),
    )
    if dataset_cls.is_file_based and not path:
        return None
    if not dataset_cls.is_file_based and not meta:
        return None

    safe_limit = min(limit, 10000)
    try:
        dataset = dataset_registry.open(path=path, meta=meta)
        dataframe = dataset.read_dataframe(nrows=safe_limit)
    except Exception as error:
        raise ValueError(f"Failed to read dataset: {error}") from error

    # Read columns and types from meta.json
    meta_dict = meta or {}
    fields = meta_dict.get("fields") or [str(col) for col in dataframe.columns]
    field_types = meta_dict.get("fieldTypes") or {
        str(field): infer_field_type(dataframe[field])
        for field in dataframe.columns
    }
    return {
        "datasetId": dataset_id,
        "fields": fields,
        "fieldTypes": field_types,
        "rows": json.loads(
            dataframe.to_json(orient="records", date_format="iso") or "[]"
        ),
        "returnedRows": len(dataframe),
        "limit": safe_limit,
    }


def delete_dataset(user_id: str, dataset_id: str) -> bool:
    dataset_dir = _resolve_dataset_dir(user_id, dataset_id)

    if dataset_dir is None or not dataset_dir.exists():
        return False

    shutil.rmtree(dataset_dir)
    return True


def inspect_excel_sheets(file: UploadFile) -> list[str]:
    return ExcelDataset.inspect_sheets(file.file, file.filename)
