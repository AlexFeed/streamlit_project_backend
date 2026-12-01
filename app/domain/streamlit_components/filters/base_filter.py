from abc import abstractmethod
from typing import Any

from app.domain.streamlit_components.base_component import BaseCompactComponent
from app.domain.streamlit_components.base_dto import BaseComponentDTO
from app.domain.streamlit_components.contexts import ExportContext


class BaseFilterComponent[TDto: BaseComponentDTO = BaseComponentDTO](
    BaseCompactComponent[TDto]
):
    """Base class for dashboard filter components that narrow dataset rows.

    Inheriting from ``BaseFilterComponent`` places a component in ``schema.filters``
    and gives it compact auto-height behavior from ``BaseCompactComponent``.
    """

    @abstractmethod
    def apply_filter(self, source_df: Any, filtered_df: Any) -> Any:
        """Apply this filter's active ``st.session_state`` value to ``filtered_df``.

        Args:
            source_df: Full unfiltered DataFrame (used to validate allowed values).
            filtered_df: Incrementally filtered DataFrame.

        Returns:
            Filtered DataFrame.
        """

    @abstractmethod
    def generate_filter_code(
        self,
        ctx: ExportContext,
        source_var: str,
        filtered_var: str,
    ) -> list[str]:
        """Generate Python statements applying this filter in exported ``app.py``.

        Args:
            ctx: Export context (may record helper names like ``to_numeric_series``).
            source_var: Variable name holding the unfiltered DataFrame.
            filtered_var: Variable name holding the filtered DataFrame to update.

        Returns:
            List of unindented Python lines.
        """
