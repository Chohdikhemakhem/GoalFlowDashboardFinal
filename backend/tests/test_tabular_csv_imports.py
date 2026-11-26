from datetime import date, datetime
from io import BytesIO

import pandas as pd
import pytest

from app.services.imports import _clean_snapshot_date, parse_excel
from app.services.restructured import _normalize_schedule_frame
from app.services.savings_accounts import _read_frame
from app.services.tabular_files import read_tabular_frame


ARABIC_NAME = "\u00c9lodie \u0627\u0644\u0639\u0631\u0628\u064a\u0629"


def _xlsx(frame: pd.DataFrame) -> bytes:
    output = BytesIO()
    frame.to_excel(output, index=False)
    return output.getvalue()


def _mcr_frame() -> pd.DataFrame:
    return pd.DataFrame([{
        "CONTRACT_NO": "000123", "CLIENT_NO": "000045", "BRANCH": "AGENCE TEST",
        "DAO_NAME": "GP \u0627\u0644\u0639\u0631\u0628\u064a\u0629", "CLIENT_NAME": ARABIC_NAME,
        "DISBURSEMENT_AMOUNT": "1,000.50", "PRINCIPAL_OUTSTANDING": "500.25",
        "TOTAL_PRINCIPAL_DUE_AMT": "10,00", "TOTAL_CUR_NO_OF_DAYS_OVERDUE": "0",
        "TOTAL_DUE_AMT": "10,50", "DISBURSEMENT_DATE": "01/10/2026", "DateEOD": "19/10/2026",
    }])


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        (date(2026, 11, 12), date(2026, 11, 12)),
        (datetime(2026, 11, 12, 21, 34), date(2026, 11, 12)),
        (datetime(2026, 11, 12, 21, 34, 56), date(2026, 11, 12)),
        (pd.Timestamp("2026-11-12 21:34:56"), date(2026, 11, 12)),
        ("12/11/2026", date(2026, 11, 12)),
        ("2026-11-12 21:34:00", date(2026, 11, 12)),
    ],
)
def test_snapshot_date_normalization_returns_a_pure_date(raw_value, expected):
    assert _clean_snapshot_date(raw_value) == expected


@pytest.mark.parametrize("raw_value", [None, "", "not-a-date"])
def test_snapshot_date_normalization_rejects_missing_or_invalid_values(raw_value):
    with pytest.raises(ValueError, match="DATEEOD"):
        _clean_snapshot_date(raw_value)


def test_mcr_parser_normalizes_mixed_snapshot_datetime_formats_before_validation():
    frame = pd.concat(
        [
            _mcr_frame().assign(CONTRACT_NO=f"00012{index}", DateEOD=value)
            for index, value in enumerate(
                [
                    datetime(2026, 11, 12, 21, 34),
                    date(2026, 11, 12),
                    pd.Timestamp("2026-11-12 21:34:56"),
                    "12/11/2026",
                    "2026-11-12 21:34:00",
                ],
                start=3,
            )
        ],
        ignore_index=True,
    )

    rows = parse_excel(_xlsx(frame), "mixed-snapshot-dates.xlsx")
    csv_rows = parse_excel(frame.to_csv(index=False, sep=";").encode("utf-8-sig"), "mixed-snapshot-dates.csv")

    assert [row.snapshot_date for row in rows] == [date(2026, 11, 12)] * 5
    assert [row.snapshot_date for row in csv_rows] == [date(2026, 11, 12)] * 5
    assert [row.contract_no for row in rows] == ["000123", "000124", "000125", "000126", "000127"]
    assert all(row.principal_outstanding == rows[0].principal_outstanding for row in rows)


@pytest.mark.parametrize("separator", [";", ","])
def test_mcr_csv_and_xlsx_produce_the_same_normalized_row(separator):
    frame = _mcr_frame()
    csv_content = frame.to_csv(index=False, sep=separator).encode("utf-8-sig")
    xlsx_row = parse_excel(_xlsx(frame), "mcr.xlsx")[0]
    csv_row = parse_excel(csv_content, "mcr.csv")[0]

    assert csv_row.contract_no == xlsx_row.contract_no == "000123"
    assert csv_row.client_id == xlsx_row.client_id == "000045"
    assert csv_row.client_name == ARABIC_NAME
    assert csv_row.disbursement_amount == xlsx_row.disbursement_amount
    assert csv_row.principal_outstanding == xlsx_row.principal_outstanding
    assert csv_row.disbursement_date == xlsx_row.disbursement_date == date(2026, 10, 1)
    assert csv_row.snapshot_date == xlsx_row.snapshot_date == date(2026, 10, 19)


@pytest.mark.parametrize("separator", [";", ","])
def test_saving_csv_and_xlsx_normalize_headers_and_values(separator):
    frame = pd.DataFrame([{
        " Account/contract Number ": "000789", "Client number": "000045",
        "Outstanding principal": "1 250,50", "Client Name": ARABIC_NAME,
    }])
    xlsx = _read_frame(_xlsx(frame), "saving.xlsx")
    csv = _read_frame(frame.to_csv(index=False, sep=separator).encode("utf-8-sig"), "saving.csv")

    assert list(csv.columns) == list(xlsx.columns) == [
        "Account/contract Number", "Client number", "Outstanding principal", "Client Name",
    ]
    assert str(csv.iloc[0]["Account/contract Number"]) == "000789"
    assert str(csv.iloc[0]["Client number"]) == "000045"
    assert csv.iloc[0]["Client Name"] == ARABIC_NAME


@pytest.mark.parametrize("separator", [";", ","])
def test_schedule_csv_and_xlsx_produce_the_same_normalized_schedule(separator):
    frame = pd.DataFrame([{
        "Num\u00e9ro Contrat Abacus (AccountNumber)": "000123", "N\u00b0 d'\u00c9ch\u00e9ance": "1",
        "Date d'\u00e9ch\u00e9ance": "19/10/2026", "Capital du": "1 000,50", "Interet du": "5,25",
    }])
    xlsx = _normalize_schedule_frame(_xlsx(frame), "schedule.xlsx")
    csv = _normalize_schedule_frame(frame.to_csv(index=False, sep=separator).encode("utf-8-sig"), "schedule.csv")

    assert csv.to_dict("records") == xlsx.to_dict("records")


def test_csv_rejects_unknown_separator_and_missing_mcr_columns():
    with pytest.raises(ValueError, match="Separateur CSV non identifiable"):
        read_tabular_frame(b"CONTRACT_NO\n000123\n", "broken.csv")
    with pytest.raises(ValueError):
        parse_excel(b"CONTRACT_NO;CLIENT_NO\n000123;000045\n", "missing.csv")
    with pytest.raises(ValueError, match="ne correspond pas"):
        read_tabular_frame(b"CONTRACT_NO;CLIENT_NO\n000123;000045\n", "renamed.xlsx")


def test_csv_reader_handles_cp1252_and_a_large_file_without_a_row_cap():
    frame = pd.DataFrame({
        "Account/contract Number": [f"{index:06d}" for index in range(10_000)],
        "Client number": "000045",
        "Client Name": "Andr\u00e9",
    })
    parsed = read_tabular_frame(frame.to_csv(index=False, sep=";").encode("cp1252"), "large.csv")
    assert len(parsed.index) == 10_000
    assert parsed.iloc[-1]["Account/contract Number"] == "009999"
    assert parsed.iloc[0]["Client Name"] == "Andr\u00e9"
