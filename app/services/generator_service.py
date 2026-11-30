import io
import zipfile
from pathlib import Path

from app.domain.datasets import BaseDataset, dataset_registry
from app.services import dataset_service
from app.services.renderers.export_render import render_export_dashboard_code
from app.utils.schema_utils import (
    get_dashboard_title,
    python_string_literal,
)

BASE_REQUIREMENTS = ("streamlit>=1.57", "pandas>=2.2")

# Helpful files for users who download and run locally
EXPORT_README_MD = r"""
# Downloaded dashboard

This archive contains a generated Streamlit dashboard. To run locally:

1. Create a Python virtual environment (recommended):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1  # PowerShell
# or .venv\Scripts\activate  # CMD
```

2. Install dependencies:

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

3. Run the app:

```powershell
python -m streamlit run app.py --server.port 8501
```

If you prefer a one-click script, use `run_local.bat` (Windows) or `run_local.sh` (Linux/macOS).
""".lstrip("\n")

EXPORT_RUN_LOCAL_BAT = """\
@echo off
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.port 8501
"""

EXPORT_RUN_LOCAL_SH = """\
#!/usr/bin/env bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.port 8501
"""


class DatasetNotFoundError(LookupError):
    """Raised when a referenced dataset does not exist for the current user."""


def generate_imports() -> list[str]:
    return [
        "from pathlib import Path",
        "",
        "import pandas as pd",
        "import streamlit as st",
        "",
    ]


def generate_dashboard_header(schema: dict) -> list[str]:
    title = python_string_literal(
        get_dashboard_title(schema),
        "Generated Dashboard",
    )

    return [
        f"st.set_page_config(page_title={title}, layout='wide')",
        f"st.title({title})",
        "st.caption('Интерактивный дашборд, созданный в Streamlit Builder')",
        "",
    ]


def _sanitize_export_sources(
    sources: list[dict],
) -> tuple[list[dict], dict[str, type[BaseDataset]]]:
    data_sources: list[dict] = []
    loaders_by_format: dict[str, type[BaseDataset]] = {}

    for ds in sources:
        dataset_cls = dataset_registry.resolve(
            format_name=ds.get("format"),
            filename=ds.get("name"),
        )
        export_source = dataset_cls.build_export_source(ds)
        export_source["format"] = dataset_cls.format_name
        data_sources.append(export_source)
        loaders_by_format[dataset_cls.format_name] = dataset_cls

    return data_sources, loaders_by_format


def generate_dataframe_setup(
    data_sources: list[dict],
    loaders_by_format: dict[str, type[BaseDataset]],
) -> list[str]:
    loader_lines = [
        "@st.cache_data(show_spinner=False)",
        "def load_dataset(source, data_dir):",
        "    file_format = source.get('format') or 'csv'",
    ]
    for index, (fmt, dataset_cls) in enumerate(loaders_by_format.items()):
        branch = "if" if index == 0 else "elif"
        loader_lines.append(f"    {branch} file_format == {fmt!r}:")
        loader_lines.extend(
            f"        {line}" for line in dataset_cls.export_loader_lines()
        )
    loader_lines.append(
        "    raise ValueError(f'Unsupported dataset format: {file_format}')"
    )

    return [
        "DATA_DIR = Path(__file__).parent / 'data'",
        f"DATA_SOURCES = {data_sources!r}",
        "",
        *loader_lines,
        "",
        "datasets = {}",
        "for source in DATA_SOURCES:",
        "    try:",
        "        datasets[source['datasetId']] = load_dataset(source, DATA_DIR)",
        "    except Exception as e:",
        "        source_label = source.get('name') or source['datasetId']",
        "        st.error(f'Failed to read data ({source_label}): {e}')",
        "        st.stop()",
        "",
    ]


def generate_streamlit_code(schema: dict) -> str:
    sanitized_sources, loaders_by_format = _sanitize_export_sources(
        schema.get("dataSources", [])
    )
    export_schema = {**schema, "dataSources": sanitized_sources}

    code: list[str] = []

    code.extend(generate_imports())
    code.extend(generate_dashboard_header(export_schema))
    code.extend(generate_dataframe_setup(sanitized_sources, loaders_by_format))
    code.extend(render_export_dashboard_code(export_schema))

    return "\n".join(code)


def _build_requirements_txt(export_sources: list[dict]) -> str:
    extra_requirements = dataset_registry.collect_export_requirements(export_sources)
    requirements = [*BASE_REQUIREMENTS, *extra_requirements]
    return "\n".join(requirements) + "\n"


def build_dashboard_zip(user_id: str, schema: dict) -> io.BytesIO:
    data_sources = schema.get("dataSources") or []
    if not data_sources:
        raise ValueError("dataSources are required")

    used_names: set[str] = set()
    dataset_files: list[tuple[Path | None, str, str | None]] = []
    resolved_sources: list[dict] = []

    for ds in data_sources:
        dataset_id = ds.get("datasetId")
        if not dataset_id:
            raise ValueError("datasetId is required")

        dataset_meta = dataset_service.get_dataset_meta(user_id, dataset_id)
        if not dataset_meta:
            raise DatasetNotFoundError("Dataset not found")

        dataset_cls = dataset_registry.resolve(
            format_name=dataset_meta.get("format") or ds.get("format"),
            filename=dataset_meta.get("name") or ds.get("name"),
        )
        ds_overrides = {key: value for key, value in ds.items() if value is not None}
        merged_source = {**dataset_meta, **ds_overrides}

        if dataset_cls.export_as_csv_snapshot:
            dataframe = dataset_service.get_dataset_dataframe(
                user_id,
                dataset_id,
                meta=dataset_meta,
            )
            if dataframe is None:
                raise DatasetNotFoundError("Dataset not found")
            source_name = f"{dataset_id}.csv"
            if source_name in used_names:
                source_name = f"{dataset_id}_{source_name}"
            used_names.add(source_name)
            dataset_files.append((None, source_name, dataframe.to_csv(index=False)))
            resolved_sources.append(
                dataset_cls.build_export_source(
                    {**merged_source, "name": source_name}
                )
            )
            continue

        if dataset_cls.is_file_based:
            dataset_path = dataset_service.get_dataset_path(user_id, dataset_id)
            if not dataset_path:
                raise DatasetNotFoundError("Dataset not found")

            source_name = dataset_meta["name"]
            if source_name in used_names:
                source_name = f"{dataset_id}_{source_name}"
            used_names.add(source_name)
            dataset_files.append((dataset_path, source_name, None))
        else:
            source_name = dataset_meta.get("name") or ds.get("name")

        resolved_sources.append(
            {
                **merged_source,
                "name": source_name,
                "format": dataset_cls.format_name,
            }
        )

    code = generate_streamlit_code({**schema, "dataSources": resolved_sources})

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        zip_file.writestr("app.py", code)
        for dataset_path, file_name, dataset_content in dataset_files:
            if dataset_content is not None:
                zip_file.writestr(f"data/{file_name}", dataset_content)
            elif dataset_path is not None:
                zip_file.write(dataset_path, f"data/{file_name}")
        zip_file.writestr("requirements.txt", _build_requirements_txt(resolved_sources))
        zip_file.writestr("README.md", EXPORT_README_MD)
        zip_file.writestr("run_local.bat", EXPORT_RUN_LOCAL_BAT)
        zip_file.writestr("run_local.sh", EXPORT_RUN_LOCAL_SH)

    buffer.seek(0)
    return buffer
