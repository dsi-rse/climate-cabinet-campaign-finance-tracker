"""The Wisconsin collector splits each year under the site's download limit

The site cuts a download off at MAX_DOWNLOAD_ROWS, so the collector asks for
counts and splits each year and transaction type by date, and a day by
amount, until every file is under the limit. These tests run the planning
against an in-memory list of transactions and the download against a fake
server built from the same list.
"""

import csv
import datetime
import io
import json
from unittest import mock

import pytest
from utils.collect.downloads import DownloadError, read_download_records
from utils.collect.finance import wisconsin
from utils.collect.finance.wisconsin import (
    COMMITTEES_URL,
    COUNT_URL,
    TRANSACTIONS_URL,
    TRUNCATION_MARKER,
    TransactionQuery,
    check_transactions_csv,
    plan_queries,
    year_date_range,
)

D = datetime.date
OCTOBER = TransactionQuery(1, D(2024, 10, 1), D(2024, 10, 31))


def counter(transactions: list[tuple[int, datetime.date, float]]):
    """A count function over (type, date, amount) rows, like the site's"""

    def count(query: TransactionQuery) -> int:
        return len(matching(transactions, query))

    return count


def matching(transactions, query: TransactionQuery) -> list:
    return [
        row
        for row in transactions
        if row[0] == query.transaction_type
        and query.date_from <= row[1] <= query.date_to
        and (query.amount_from is None or row[2] >= query.amount_from)
        and (query.amount_to is None or row[2] <= query.amount_to)
    ]


def test_query_params_are_what_the_site_expects():
    query = TransactionQuery(2, D(2024, 10, 1), D(2024, 10, 31), 10.01, None)
    assert query.params() == {
        "dateFrom": "2024-10-01",
        "dateTo": "2024-10-31",
        "transactionType": [2],
        "amountFrom": 10.01,
    }
    assert (
        query.file_name() == "disbursements_2024-10-01_2024-10-31_amount_10.01_max.csv"
    )
    assert OCTOBER.file_name() == "receipts_2024-10-01_2024-10-31.csv"


def test_a_range_is_halved_by_date_and_a_day_by_amount():
    first, second = OCTOBER.halves()
    assert (first.date_from, first.date_to) == (D(2024, 10, 1), D(2024, 10, 16))
    assert (second.date_from, second.date_to) == (D(2024, 10, 17), D(2024, 10, 31))

    day = TransactionQuery(1, D(2024, 10, 21), D(2024, 10, 21))
    low, high = day.halves()
    assert (low.amount_from, low.amount_to) == (None, 10.0)
    assert (high.amount_from, high.amount_to) == (10.01, None)
    # the next split lies inside the remaining bounds
    assert high.halves()[0].amount_to == 20.0
    # past the last split there is nothing left to split
    assert TransactionQuery(1, D(2024, 10, 21), D(2024, 10, 21), 5000.01).halves() == []


def test_plan_splits_a_range_until_each_part_is_under_the_limit():
    transactions = [
        (1, D(2024, 10, day), 25.0) for day in range(1, 32) for _ in range(60)
    ]
    plan = plan_queries(counter(transactions), OCTOBER, max_rows=100)
    # each part is one day (60 rows); together they cover October in order
    assert all(part.date_from == part.date_to for part in plan)
    assert [part.date_from for part in plan] == [D(2024, 10, d) for d in range(1, 32)]
    assert sum(len(matching(transactions, part)) for part in plan) == len(transactions)


def test_plan_leaves_out_empty_ranges_and_keeps_the_rest_whole():
    transactions = [(1, D(2024, 10, 20), 25.0)] * 50
    plan = plan_queries(counter(transactions), OCTOBER, max_rows=100)
    assert plan == [OCTOBER]
    assert plan_queries(counter([]), OCTOBER, max_rows=100) == []


def test_plan_splits_a_busy_day_by_amount():
    day = D(2024, 10, 21)
    transactions = [(1, day, 5.0)] * 80 + [(1, day, 15.0)] * 80 + [(1, day, 500.0)] * 80
    plan = plan_queries(
        counter(transactions), TransactionQuery(1, day, day), max_rows=100
    )
    assert [(part.amount_from, part.amount_to) for part in plan] == [
        (None, 10.0),
        (10.01, 20.0),
        (20.01, None),
    ]
    assert sum(len(matching(transactions, part)) for part in plan) == 240


def test_plan_fails_when_a_day_cannot_be_split():
    day = D(2024, 10, 21)
    transactions = [(1, day, 10000.0)] * 150
    with pytest.raises(DownloadError, match="150 receipts on 2024-10-21 .*limit"):
        plan_queries(counter(transactions), TransactionQuery(1, day, day), max_rows=100)


def test_year_range_is_clipped_to_the_requested_dates():
    assert year_date_range(2024, None, None) == (D(2024, 1, 1), D(2024, 12, 31))
    assert year_date_range(2024, D(2024, 10, 1), D(2025, 3, 1)) == (
        D(2024, 10, 1),
        D(2024, 12, 31),
    )
    assert year_date_range(2025, D(2024, 10, 1), D(2025, 3, 1)) == (
        D(2025, 1, 1),
        D(2025, 3, 1),
    )


def transactions_csv(rows: list[list[str]], truncated: bool = False) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["ID", "Date", "Amount", "Comment"])
    writer.writerows(rows)
    if truncated:
        writer.writerow(["", "", "0", f"{TRUNCATION_MARKER} which is set to 99999"])
    return buffer.getvalue().encode()


def test_a_cut_off_download_is_rejected(tmp_path):
    path = tmp_path / "receipts.csv"
    path.write_bytes(transactions_csv([["1", "10/01/2024", "5", ""]] * 3))
    assert check_transactions_csv(path) == 3

    path.write_bytes(
        transactions_csv([["1", "10/01/2024", "5", ""]] * 3, truncated=True)
    )
    with pytest.raises(DownloadError, match="cut off .* after 3 rows"):
        check_transactions_csv(path)

    path.write_bytes(b"<html>maintenance</html>")
    with pytest.raises(DownloadError, match="Expected a transactions CSV"):
        check_transactions_csv(path)


class FakeSite:
    """Answers the collector's requests from a list of (type, date, amount)

    Args:
        transactions: The site's transactions.
        fail_downloads_for: Years whose transaction downloads return 500.
        truncate: If True, every transactions download ends with the cut-off
            marker row.
    """

    def __init__(self, transactions, fail_downloads_for=(), truncate=False):
        self.transactions = transactions
        self.fail_downloads_for = fail_downloads_for
        self.truncate = truncate
        self.downloads = []

    def get(self, url, params=None, **kwargs):
        from tests.conftest import build_response

        if url == COUNT_URL:
            query = self._query(json.loads(params["input"])["json"])
            body = json.dumps(
                {"result": {"data": {"json": len(matching(self.transactions, query))}}}
            )
            return build_response(content=body.encode(), url=url)
        if url == COMMITTEES_URL:
            return build_response(
                content=b"Registrant ID,Registrant Name\n0100001,Friends of Sam\n",
                url=url,
            )
        assert url == TRANSACTIONS_URL
        query = self._query(json.loads(params["queryParams"]))
        self.downloads.append(query)
        if query.date_from.year in self.fail_downloads_for:
            return build_response(status_code=500, reason="Server Error", url=url)
        rows = [
            [str(i), row[1].strftime("%m/%d/%Y"), f"{row[2]:g}", ""]
            for i, row in enumerate(matching(self.transactions, query))
        ]
        return build_response(
            content=transactions_csv(rows, truncated=self.truncate), url=url
        )

    @staticmethod
    def _query(params: dict) -> TransactionQuery:
        return TransactionQuery(
            params["transactionType"][0],
            D.fromisoformat(params["dateFrom"]),
            D.fromisoformat(params["dateTo"]),
            params.get("amountFrom"),
            params.get("amountTo"),
        )


def run(site: FakeSite, tmp_path, max_rows: int = 100, **arguments):
    session = mock.MagicMock()
    session.get.side_effect = site.get
    with (
        mock.patch.object(wisconsin.requests, "Session", return_value=session),
        mock.patch.object(wisconsin, "MAX_DOWNLOAD_ROWS", max_rows),
    ):
        wisconsin.download_WI_data(output_directory=tmp_path, **arguments)


def test_each_year_is_saved_in_files_under_the_limit_and_logged(tmp_path):
    transactions = (
        [(1, D(2024, 10, day), 25.0) for day in range(1, 32) for _ in range(10)]
        + [(2, D(2024, 10, 5), 99.0)] * 5
        + [(1, D(2025, 2, 1), 25.0)] * 7
    )
    site = FakeSite(transactions)
    run(site, tmp_path, max_rows=100, start_date="2024-10-01", end_date="2025-03-31")

    files = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*.csv"))
    receipt_files = [f for f in files if "/receipts_2024" in f]
    # the 2024 range runs from the start date to the end of the year; 310
    # receipts in it need at least four files, the 5 disbursements one
    assert len(receipt_files) >= 4
    assert files == [
        "2024/disbursements_2024-10-01_2024-12-31.csv",
        *receipt_files,
        "2025/receipts_2025-01-01_2025-03-31.csv",
        "committees.csv",
    ]
    rows_per_file = {f: check_transactions_csv(tmp_path / f) for f in files[:-1]}
    assert max(rows_per_file.values()) <= 100
    assert sum(rows_per_file[f] for f in receipt_files) == 310
    assert rows_per_file["2025/receipts_2025-01-01_2025-03-31.csv"] == 7
    # every transaction was downloaded once
    assert sum(len(matching(transactions, q)) for q in site.downloads) == len(
        transactions
    )

    records = read_download_records(tmp_path)
    assert records[0]["path"] == "committees.csv"
    assert sorted(r["path"] for r in records[1:]) == files[:-1]
    disbursements = next(r for r in records if r["path"] == files[0])
    assert disbursements["url"].startswith(TRANSACTIONS_URL)
    assert disbursements["query"] == {
        "dateFrom": "2024-10-01",
        "dateTo": "2024-12-31",
        "transactionType": [2],
    }
    assert disbursements["expected_rows"] == disbursements["rows"] == 5
    assert [e["path"] for e in disbursements["extracted"]] == [files[0]]


def test_a_failed_year_keeps_the_other_years_and_fails_the_run(tmp_path):
    transactions = [(1, D(2024, 6, 1), 25.0)] * 3 + [(1, D(2025, 6, 1), 25.0)] * 3
    with pytest.raises(DownloadError, match="2025: .*500") as error:
        run(
            FakeSite(transactions, fail_downloads_for=[2025]),
            tmp_path,
            start_year=2024,
            end_year=2025,
        )
    assert "2024" not in str(error.value).split("\n", 1)[1]
    assert (tmp_path / "2024" / "receipts_2024-01-01_2024-12-31.csv").exists()
    assert not (tmp_path / "2025").exists()
    assert [r["path"] for r in read_download_records(tmp_path)] == [
        "committees.csv",
        "2024/receipts_2024-01-01_2024-12-31.csv",
    ]


def test_a_cut_off_download_fails_the_year_and_keeps_the_earlier_files(tmp_path):
    transactions = [(1, D(2024, 6, 1), 25.0)] * 3
    earlier = tmp_path / "2024" / "receipts_2024-01-01_2024-06-30.csv"
    earlier.parent.mkdir()
    earlier.write_text("earlier download")
    with pytest.raises(DownloadError, match="2024: .*cut off"):
        run(
            FakeSite(transactions, truncate=True),
            tmp_path,
            start_year=2024,
            end_year=2024,
        )
    assert earlier.read_text() == "earlier download"
    assert not (tmp_path / "2024" / "receipts_2024-01-01_2024-12-31.csv").exists()


def test_a_new_download_replaces_the_files_of_the_earlier_one(tmp_path):
    transactions = [(1, D(2024, 6, day), 25.0) for day in (1, 2, 3)]
    run(FakeSite(transactions), tmp_path, max_rows=100, start_year=2024, end_year=2024)
    assert (tmp_path / "2024" / "receipts_2024-01-01_2024-12-31.csv").exists()
    # with a lower limit the year is split differently; the old file goes,
    # since the new files would otherwise repeat its rows
    run(FakeSite(transactions), tmp_path, max_rows=2, start_year=2024, end_year=2024)
    files = sorted((tmp_path / "2024").iterdir())
    assert "receipts_2024-01-01_2024-12-31.csv" not in [p.name for p in files]
    assert sum(check_transactions_csv(path) for path in files) == 3
