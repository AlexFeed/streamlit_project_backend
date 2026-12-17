import io
import zipfile
from pathlib import Path

from app.domain.datasets import BaseDataset, dataset_registry
from app.domain.streamlit_components import (
    build_export_helpers_code,
    component_registry,
    unique_identifier,
)
from app.services import dataset_service
from app.services.renderers.export_render import (
    render_export_dashboard_code,
    render_export_styles,
)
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
    """Return top-level import statements for exported ``app.py``.

    Returns:
        List of Python import lines.
    """
    return [
        "from pathlib import Path",
        "",
        "import pandas as pd",
        "import streamlit as st",
        "",
    ]


def generate_dashboard_header(schema: dict) -> list[str]:
    """Emit page config, ``styles.css`` injection, and title lines for exported ``app.py``.

    Args:
        schema: Normalized dashboard schema dictionary.

    Returns:
        List of Python lines configuring the Streamlit page header.
    """
    title = python_string_literal(
        get_dashboard_title(schema),
        "Generated Dashboard",
    )

    return [
        f"st.set_page_config(page_title={title}, layout='wide')",
        "_styles_path = Path(__file__).parent / 'styles.css'",
        "if _styles_path.exists():",
        "    st.markdown(",
        "        f'<style>{_styles_path.read_text(encoding=\"utf-8\")}</style>',",
        "        unsafe_allow_html=True,",
        "    )",
        "",
        f"st.title({title})",
        "st.caption('Интерактивный дашборд, созданный в Streamlit Builder')",
        "",
    ]


def _sanitize_export_sources(
    sources: list[dict],
) -> list[tuple[dict, type[BaseDataset]]]:
    """Resolve dataset classes and sanitize export source metadata.

    Args:
        sources: Raw ``dataSources`` entries from the dashboard schema.

    Returns:
        List of ``(export_source, dataset_cls)`` pairs safe for code generation.
    """
    sanitized: list[tuple[dict, type[BaseDataset]]] = []

    for ds in sources:
        dataset_cls = dataset_registry.resolve(
            format_name=ds.get("format"),
            filename=ds.get("name"),
        )
        export_source = dataset_cls.build_export_source(ds)
        export_source["format"] = dataset_cls.format_name
        sanitized.append((export_source, dataset_cls))

    return sanitized


def _allocate_dataset_identifiers(
    sanitized_sources: list[tuple[dict, type[BaseDataset]]],
) -> list[tuple[dict, type[BaseDataset], str, str]]:
    """Assign collision-free ``load_<slug>`` and ``df_<slug>`` identifiers per dataset.

    Args:
        sanitized_sources: Sanitized ``(source, dataset_cls)`` pairs.

    Returns:
        List of ``(source, dataset_cls, loader_fn, df_var)`` tuples.
    """
    used_slugs: set[str] = set()
    allocated: list[tuple[dict, type[BaseDataset], str, str]] = []

    for index, (source, dataset_cls) in enumerate(sanitized_sources, start=1):
        stem = Path(str(source.get("name") or f"dataset_{index}")).stem
        slug = unique_identifier(stem, f"dataset_{index}", used_slugs)
        allocated.append((source, dataset_cls, f"load_{slug}", f"df_{slug}"))

    return allocated


def generate_dataframe_setup(
    allocated_sources: list[tuple[dict, type[BaseDataset], str, str]],
) -> list[str]:
    """Generate cached loader functions and guarded DataFrame loading blocks.

    Args:
        allocated_sources: Tuples of ``(source, dataset_cls, loader_fn, df_var)``.

    Returns:
        List of Python lines defining dataset loaders and binding DataFrame variables.
    """
    lines: list[str] = [
        "# --- Data loading ---",
        "DATA_DIR = Path(__file__).parent / 'data'",
        "",
    ]

    for source, dataset_cls, loader_fn, _ in allocated_sources:
        body = dataset_cls.export_direct_loader_lines(source, data_dir_var="DATA_DIR")
        lines.extend(
            [
                "@st.cache_data(show_spinner=False)",
                f"def {loader_fn}() -> pd.DataFrame:",
                *(f"    {line}" for line in body),
                "",
            ]
        )

    for source, _, loader_fn, df_var in allocated_sources:
        source_label = source.get("name") or source["datasetId"]
        lines.extend(
            [
                "try:",
                f"    {df_var} = {loader_fn}()",
                "except Exception as error:",
                f"    st.error(f'Failed to read data ({source_label}): {{error}}')",
                "    st.stop()",
                "",
            ]
        )

    return lines


def generate_export_bundle(schema: dict) -> tuple[str, str]:
    """Generate both standalone ``app.py`` source code and ``styles.css`` for ``schema``.

    Args:
        schema: Validated dashboard schema dictionary.

    Returns:
        Tuple ``(app_py_source, styles_css_source)``.
    """
    sanitized_pairs = _sanitize_export_sources(schema.get("dataSources", []))
    allocated_sources = _allocate_dataset_identifiers(sanitized_pairs)
    sanitized_sources = [source for source, _ in sanitized_pairs]
    export_schema = {**schema, "dataSources": sanitized_sources}

    dataset_vars = {
        str(source["datasetId"]): df_var for source, _, _, df_var in allocated_sources
    }
    dashboard_lines, used_helpers, used_chart_types = render_export_dashboard_code(
        export_schema,
        dataset_vars=dataset_vars,
    )
    theme = str(export_schema.get("dashboard", {}).get("theme", "dark"))
    helpers_lines = build_export_helpers_code(
        used_helpers,
        used_chart_types,
        theme=theme,
    )
    styles_css = render_export_styles(export_schema)

    code: list[str] = []
    code.extend(generate_imports())
    code.extend(generate_dashboard_header(export_schema))
    if helpers_lines:
        code.extend(helpers_lines)
    code.extend(generate_dataframe_setup(allocated_sources))
    code.extend(dashboard_lines)

    return "\n".join(code), styles_css


def generate_streamlit_code(schema: dict) -> str:
    """Generate standalone readable ``app.py`` source code for ``schema``.

    Args:
        schema: Validated dashboard schema dictionary.

    Returns:
        Standalone Python source code for ``app.py``.
    """
    app_code, _ = generate_export_bundle(schema)
    return app_code


def _build_requirements_txt(
    export_sources: list[dict],
    schema: dict | None = None,
) -> str:
    """Collect deduplicated pip requirements for datasets and dashboard components.

    Args:
        export_sources: Resolved export source metadata entries.
        schema: Optional dashboard schema used to collect component-level requirements.

    Returns:
        Newline-terminated ``requirements.txt`` file contents.
    """
    requirements: list[str] = list(BASE_REQUIREMENTS)
    for req in dataset_registry.collect_export_requirements(export_sources):
        if req not in requirements:
            requirements.append(req)
    if schema is not None:
        for req in component_registry.collect_export_requirements(schema):
            if req not in requirements:
                requirements.append(req)
    return "\n".join(requirements) + "\n"


def build_dashboard_zip(user_id: str, schema: dict) -> io.BytesIO:
    """Package standalone ``app.py``, ``styles.css``, data files, and helper scripts into a ZIP archive.

    Args:
        user_id: Owner user identifier used to resolve stored datasets.
        schema: Validated dashboard schema dictionary.

    Returns:
        In-memory ``BytesIO`` stream positioned at byte 0 containing the ZIP archive.
    """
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
                dataset_cls.build_export_source({**merged_source, "name": source_name})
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

    export_schema = {**schema, "dataSources": resolved_sources}
    code, styles_css = generate_export_bundle(export_schema)

    root_dir = "dashboard_project"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        theme = str(schema.get("dashboard", {}).get("theme", "dark"))
        zip_file.writestr(f"{root_dir}/app.py", code)
        zip_file.writestr(f"{root_dir}/styles.css", styles_css)
        if theme == "light":
            zip_file.writestr(
                f"{root_dir}/.streamlit/config.toml",
                '[theme]\nbase = "light"\n',
            )
        for dataset_path, file_name, dataset_content in dataset_files:
            if dataset_content is not None:
                zip_file.writestr(f"{root_dir}/data/{file_name}", dataset_content)
            elif dataset_path is not None:
                zip_file.write(dataset_path, f"{root_dir}/data/{file_name}")
        zip_file.writestr(
            f"{root_dir}/requirements.txt",
            _build_requirements_txt(resolved_sources, export_schema),
        )
        zip_file.writestr(f"{root_dir}/README.md", EXPORT_README_MD)
        zip_file.writestr(f"{root_dir}/run_local.bat", EXPORT_RUN_LOCAL_BAT)
        zip_file.writestr(f"{root_dir}/run_local.sh", EXPORT_RUN_LOCAL_SH)

    buffer.seek(0)
    return buffer
