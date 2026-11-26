"""Safe, shared readers for operational Excel and CSV imports."""
from __future__ import annotations

import csv
from io import BytesIO, StringIO
from pathlib import Path

import pandas as pd


SUPPORTED_TABULAR_SUFFIXES = {".xlsx", ".xls", ".csv"}
_XLSX_SIGNATURE = b"PK\x03\x04"
_XLS_SIGNATURE = bytes.fromhex("D0CF11E0A1B11AE1")


def validate_tabular_filename(filename: str | None) -> None:
    suffix = Path(filename or "").suffix.lower()
    if suffix not in SUPPORTED_TABULAR_SUFFIXES:
        raise ValueError("Format non autorise : utilisez un fichier .xlsx, .xls ou .csv.")


def read_tabular_frame(content: bytes, filename: str) -> pd.DataFrame:
    """Read an Excel or CSV payload into the same dataframe contract.

    CSV identifiers remain strings (not floats) so leading zeroes are kept.
    The filename is checked against the actual binary/text payload so a CSV
    renamed to .xlsx cannot silently enter an Excel import path.
    """
    validate_tabular_filename(filename)
    suffix = Path(filename).suffix.lower()
    actual = detect_tabular_format(content)
    expected = "csv" if suffix == ".csv" else "excel"
    if actual != expected:
        raise ValueError(
            f"Le contenu du fichier ne correspond pas a son extension {suffix}. "
            f"Format detecte : {actual.upper()}."
        )
    if actual == "csv":
        return _read_csv_frame(content)
    return _read_excel_frame(content)


def detect_csv_encoding_from_path(path: str | Path) -> str:
    """Return an explicit, deterministic encoding for large streamed CSVs."""
    with Path(path).open("rb") as source:
        sample = source.read(65_536)
    return _decode_csv(sample)[1]


def detect_tabular_format(content: bytes) -> str:
    """Identify the actual payload type before an import is queued."""
    return _detect_format(content)


def sniff_csv_delimiter(sample: str) -> str:
    first_lines = "\n".join(line for line in sample.splitlines() if line.strip())[:16_384]
    if not first_lines:
        raise ValueError("CSV vide ou sans en-tete.")
    try:
        dialect = csv.Sniffer().sniff(first_lines, delimiters=";,")
        delimiter = dialect.delimiter
    except csv.Error as exc:
        raise ValueError("Separateur CSV non identifiable : utilisez ';' ou ','.") from exc
    header = next(csv.reader([first_lines.splitlines()[0]], delimiter=delimiter), [])
    if len(header) < 2:
        raise ValueError("Separateur CSV non identifiable : l'en-tete ne contient pas plusieurs colonnes.")
    return delimiter


def _detect_format(content: bytes) -> str:
    if content.startswith(_XLSX_SIGNATURE) or content.startswith(_XLS_SIGNATURE):
        return "excel"
    # A CSV is text.  Decode it here to reject arbitrary binary payloads with
    # a useful error before pandas has a chance to misinterpret it.
    text, _encoding = _decode_csv(content[:65_536])
    sniff_csv_delimiter(text)
    return "csv"


def _decode_csv(content: bytes) -> tuple[str, str]:
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            return content.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise ValueError("Encodage CSV non pris en charge : utilisez UTF-8, UTF-8 BOM ou Windows-1252.")


def _read_csv_frame(content: bytes) -> pd.DataFrame:
    text, _encoding = _decode_csv(content)
    delimiter = sniff_csv_delimiter(text)
    try:
        frame = pd.read_csv(
            StringIO(text), sep=delimiter, dtype=object, engine="python", on_bad_lines="error"
        )
    except Exception as exc:
        raise ValueError(f"CSV mal forme : {exc}") from exc
    return _clean_headers(frame)


def _read_excel_frame(content: bytes) -> pd.DataFrame:
    try:
        frame = pd.read_excel(BytesIO(content), engine="openpyxl", dtype=object)
    except Exception:
        try:
            frame = pd.read_excel(BytesIO(content), engine="calamine", dtype=object)
        except Exception:
            frame = pd.read_excel(BytesIO(content), dtype=object)
    return _clean_headers(frame)


def _clean_headers(frame: pd.DataFrame) -> pd.DataFrame:
    frame.columns = [str(column).strip() for column in frame.columns]
    if not len(frame.columns):
        raise ValueError("Fichier vide ou sans en-tetes.")
    if len(set(frame.columns)) != len(frame.columns):
        raise ValueError("Colonnes dupliquees dans le fichier.")
    return frame
