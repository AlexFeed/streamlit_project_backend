import codecs
import csv
from pathlib import Path
from typing import Any, ClassVar

import pandas as pd

from app.domain.datasets.base_dataset import FileDataset


def detect_file_encoding(file_path: Path, sample_size: int = 65536) -> str:
    """
    Full automatic encoding detection:
    1. BOM signatures (utf-8-sig, utf-16-le, utf-16-be)
    2. Fast-path for valid UTF-8
    3. Universal charset-normalizer detector
    4. Fallback for corrupted data

    Args:
        file_path: Path to the text file to inspect.
        sample_size: Number of leading bytes to read for encoding detection.

    Returns:
        Normalized Python codec name (e.g. ``"utf-8"``, ``"utf-8-sig"``, ``"cp1251"``).
    """
    with file_path.open("rb") as f:
        raw = f.read(sample_size)

    if not raw:
        return "utf-8"

    # 1. Check BOM signatures (critical for Excel exports)
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if raw.startswith(b"\xff\xfe"):
        return "utf-16-le"
    if raw.startswith(b"\xfe\xff"):
        return "utf-16-be"

    # 2. Check strict UTF-8
    try:
        raw.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        pass

    # 3. Universal statistical detection
    try:
        import charset_normalizer

        matches = charset_normalizer.from_bytes(raw)
        best = matches.best()
        if best and best.encoding:
            enc = best.encoding.lower()
            # mac_cyrillic is a common false-positive artifact of charset-normalizer on Cyrillic text:
            # in real-world systems (Excel, 1C) it is always Windows-1251 (CP1251)
            if "mac" in enc and "cyrillic" in enc:
                return "cp1251"
            try:
                return codecs.lookup(enc).name
            except Exception:
                return enc
    except Exception:
        pass

    # 4. Fallback when the file is heavily corrupted
    try:
        raw.decode("cp1251")
        return "cp1251"
    except UnicodeDecodeError:
        pass

    raise ValueError(
        f"Failed to automatically detect encoding for file '{file_path.name}'. "
        "Please select the encoding manually when uploading the dataset."
    )


class DelimitedDataset(FileDataset):
    """Base class for delimiter-separated text datasets (CSV, TSV)."""

    default_delimiter: ClassVar[str] = ","

    def __init__(
        self,
        path: Path | str,
        delimiter: str | None = None,
        encoding: str | None = None,
        **options: Any,
    ) -> None:
        """Initialize a delimited text dataset with optional delimiter and encoding overrides.

        Args:
            path: Path to the delimited file on disk.
            delimiter: Column delimiter character, ``"auto"``, or ``None`` for auto-detection.
            encoding: Character encoding name, ``"auto"``, or ``None`` for auto-detection.
            **options: Additional options forwarded to ``FileDataset``.

        Returns:
            None.
        """
        super().__init__(path=path, **options)
        self.delimiter = delimiter
        self.encoding = encoding

    def detect_options(self) -> dict[str, Any]:
        """Auto-detect file encoding and column delimiter when not explicitly provided.

        Returns:
            Dictionary with resolved ``"delimiter"`` and ``"encoding"`` values.
        """
        if not self.encoding or self.encoding == "auto":
            # Auto-detect the data source encoding
            self.encoding = detect_file_encoding(self.path)

        if not self.delimiter or self.delimiter == "auto":
            # Auto-detect the delimiter using Python's CSV sniffer
            try:
                with self.path.open("r", encoding=self.encoding, errors="ignore") as f:
                    sample = "".join([f.readline() for _ in range(5)])
                    sniffed = csv.Sniffer().sniff(sample, delimiters=",;\t| ")
                    self.delimiter = sniffed.delimiter
            except Exception:
                self.delimiter = self.default_delimiter

        return {
            "delimiter": self.delimiter,
            "encoding": self.encoding,
        }

    def read_dataframe(self, nrows: int | None = None) -> pd.DataFrame:
        """Read the delimited text file into a pandas DataFrame.

        Args:
            nrows: Optional maximum number of rows to read; ``None`` reads the entire file.

        Returns:
            Loaded pandas DataFrame.
        """
        sep = self.delimiter or self.default_delimiter
        return pd.read_csv(
            self.path,
            sep=sep,
            encoding=self.encoding,
            nrows=nrows,
            low_memory=False,
        )

    @classmethod
    def build_export_source(cls, source: dict[str, Any]) -> dict[str, Any]:
        """Build export metadata including delimiter and encoding settings.

        Args:
            source: Raw data source metadata dictionary.

        Returns:
            Export source metadata dict with ``"delimiter"`` and ``"encoding"`` keys added.
        """
        return {
            **super().build_export_source(source),
            "delimiter": source.get("delimiter"),
            "encoding": source.get("encoding"),
        }

    @classmethod
    def export_direct_loader_lines(
        cls,
        source: dict[str, Any],
        data_dir_var: str = "DATA_DIR",
    ) -> list[str]:
        """Return direct ``pd.read_csv`` lines for a standalone cached loader in ``app.py``.

        Args:
            source: Sanitized export data source metadata (name, delimiter, encoding).
            data_dir_var: Name of the ``Path`` variable pointing to the exported ``data/`` directory.

        Returns:
            List of Python statement lines that resolve the file path and call ``pd.read_csv``.
        """
        filename = source.get("name") or "data.csv"
        sep = source.get("delimiter") or cls.default_delimiter
        encoding = source.get("encoding")
        args = ["path"]
        if sep != ",":
            args.append(f"sep={sep!r}")
        if encoding:
            args.append(f"encoding={encoding!r}")
        args.append("low_memory=False")
        return [
            f"path = {data_dir_var} / {filename!r}",
            "if not path.exists():",
            "    raise FileNotFoundError(f'Data file not found: {path}')",
            f"return pd.read_csv({', '.join(args)})",
        ]


class CsvDataset(DelimitedDataset):
    """Comma/delimiter-separated CSV dataset."""

    format_name: ClassVar[str] = "csv"
    extensions: ClassVar[tuple[str, ...]] = (".csv",)
    default_delimiter: ClassVar[str] = ","


class TsvDataset(DelimitedDataset):
    """Tab-separated TSV dataset."""

    format_name: ClassVar[str] = "tsv"
    extensions: ClassVar[tuple[str, ...]] = (".tsv",)
    default_delimiter: ClassVar[str] = "\t"
