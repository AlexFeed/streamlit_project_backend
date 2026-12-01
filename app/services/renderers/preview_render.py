import os
import sys
from pathlib import Path

import requests
import streamlit as st

# Ensure backend root is importable even when preview_render.py is run standalone.
_BACKEND_ROOT = str(Path(__file__).resolve().parents[3])
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from app.domain.datasets import dataset_registry  # noqa: E402
from app.domain.streamlit_components import (  # noqa: E402
    NATIVE_PAGE_STYLE,
    render_multipage_dashboard,
)

# Server-side script executed by Streamlit runtime for live dashboard preview

API_BASE = os.getenv(
    "STREAMLIT_BUILDER_API_BASE",
    "http://localhost:8000",
).rstrip("/")

st.set_page_config(
    page_title="Streamlit Builder Preview",
    page_icon="📊",
    layout="wide",
)

# Apply global dark styling before rendering any elements to prevent layout shifts
st.markdown(NATIVE_PAGE_STYLE, unsafe_allow_html=True)

# The query string is present on the initial preview URL, but Streamlit removes
# it when st.navigation changes the page path. Persist the ID in Session State
# so every page in the same preview keeps using the original backend session.
params = st.query_params
query_session_id = params.get("session_id")
if query_session_id:
    st.session_state["_builder_preview_session_id"] = query_session_id

session_id = query_session_id or st.session_state.get("_builder_preview_session_id")

if not session_id:
    st.error("No preview session")
    st.stop()

# Fetch project schema and dataset paths from backend API
try:
    response = requests.get(
        f"{API_BASE}/preview/{session_id}",
        timeout=10,
    )
except requests.RequestException as error:
    st.error(f"Backend preview unavailable: {error}")
    st.stop()

if response.status_code != 200:
    st.error("Preview session not found")
    st.stop()

data = response.json()
schema = data["schema"]
datasets_paths = data.get("datasetsPaths") or {}


def notify_parent_ready():
    """Notify the parent modal window via postMessage that the dashboard is rendered."""
    st.iframe(
        """
        <script>
            try {
                window.parent.postMessage({ type: 'streamlit:ready' }, '*');
                window.top.postMessage({ type: 'streamlit:ready' }, '*');
            } catch (e) {}
        </script>
        """,
        width="content",
        height="content",
        tab_index=-1,
    )


# Cache loaded datasets in memory to speed up subsequent filter reruns
@st.cache_data(show_spinner=False, max_entries=32)
def load_dataset(
    ds_config: dict,
    file_path: str | None = None,
    file_signature: tuple[int, int] | None = None,
):
    """Load a preview dataset DataFrame via ``dataset_registry``.

    Args:
        ds_config: Dataset metadata dict from ``schema["dataSources"]``.
        file_path: Optional local file path resolved by the backend preview API.
        file_signature: ``(mtime_ns, size)`` cache-busting key so edited files reload.

    Returns:
        Loaded pandas DataFrame.
    """
    del file_signature
    return dataset_registry.open(meta=ds_config, path=file_path).read_dataframe()


# Combine dataset IDs declared in schema.dataSources with any file paths returned by
# the backend preview session, preserving declaration order.
data_sources_by_id = {
    ds.get("datasetId"): ds
    for ds in schema.get("dataSources", [])
    if ds.get("datasetId")
}
dataset_ids = list(dict.fromkeys([*data_sources_by_id.keys(), *datasets_paths.keys()]))

datasets = {}
for ds_id in dataset_ids:
    ds_config = data_sources_by_id.get(ds_id, {})
    file_path = datasets_paths.get(ds_id)
    try:
        # Include mtime and byte size in the cache key so re-uploaded datasets
        # invalidate @st.cache_data automatically.
        file_signature = None
        if file_path is not None:
            file_stat = Path(file_path).stat()
            file_signature = (file_stat.st_mtime_ns, file_stat.st_size)
        datasets[ds_id] = load_dataset(ds_config, file_path, file_signature)
    except Exception as error:
        display_name = ds_config.get("name") or ds_id
        st.error(f"Failed to read data ({display_name}): {error}")
        st.stop()

dashboard_title = schema.get("dashboard", {}).get("title") or "Streamlit Dashboard"
st.title(dashboard_title)

# Generate all dashboard pages, components, and grid layout
# (applies page-scoped filters and dispatches single-page vs st.navigation rendering).
render_multipage_dashboard(schema, datasets)

# Notify parent modal that all components and charts are loaded
notify_parent_ready()
