"""Collect Wisconsin campaign finance data from the Ethics Commission's site

Data comes from the Wisconsin Ethics Commission's Campaign Finance Information
System at https://campaignfinance.wi.gov (the older address, cfis.wi.gov,
redirects there since the system was replaced by the "Sunshine" application in
2026). The site has no bulk download page; its "Browse Data" pages
(https://campaignfinance.wi.gov/browse-data) offer "Download results" buttons
that call these endpoints, which this module calls directly:

- ``/api/data-download/transactions?queryParams=<JSON>``: every receipt,
  disbursement and conduit contribution matching the filter, as CSV. The
  filter keys used here are ``dateFrom`` and ``dateTo`` (inclusive, by the
  transaction date), ``transactionType`` (a list of type ids: 1 Contribution,
  2 Disbursement, 3 Conduit Contribution; no other type exists, the three sum
  to the site's total) and ``amountFrom``/``amountTo`` (inclusive).
- ``/api/data-download/committees?queryParams={}``: every registrant
  (candidate committees, PACs, parties, conduits, ...), as CSV.
- ``/api/trpc/publicFrontendApi.getTransactionsTotalCount?input=<JSON>``:
  the number of transactions matching a filter.

A download is cut off at the site's ``max_public_data_download_rows`` setting
(99,999): the server answers with status 200, the first rows, and a last row
whose Comment says "Further download stopped because of the max public data
download rows limit". Wisconsin has 0.2 to 1.2 million transactions a year
since 2008 (13.6 million in all as of 2026-11), so each year and transaction
type is split into date ranges whose count is under the limit, using the
count endpoint; a single day over the limit is split further by amount. The
busiest day so far, 2018-10-22, had 67,286 contributions. Each file is checked
for the cut-off row before it replaces an earlier download.

Files are saved as ``<year>/receipts_<from>_<to>.csv``,
``<year>/disbursements_<from>_<to>.csv`` and
``<year>/conduit_contributions_<from>_<to>.csv``, with ``_amount_<low>_<high>``
added when a day was split by amount, plus ``committees.csv``. The date
ranges a year is split into depend on the counts at download time, so a
year's files are replaced as a set (see
utils.collect.downloads.replace_extracted_files).

Data notes:
- The export holds the current version of each transaction. An amended report
  updates its transactions in place rather than adding rows, and a row lists
  the report(s) it is on; there is no superseded-row marker.
- "Contribution" rows are the receiving committee's report; "Disbursement"
  rows the paying committee's; "Conduit Contribution" rows are a conduit's
  report of money it passed on to a candidate (the candidate reports the same
  money as a Contribution in the "Conduit Contribution" category).
- Only 603 transactions are dated before 2008, so that is the default first
  year; pass ``--start-year`` to fetch earlier ones.
- Wis. Stat. § 11.1304(12): information from campaign finance reports may not
  be sold or used for any commercial purpose.
"""

from __future__ import annotations

import csv
import datetime
import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from http import HTTPStatus
from pathlib import Path

import requests
from tqdm import tqdm

from utils.collect.downloads import (
    DownloadError,
    append_download_record,
    replace_extracted_files,
    save_response,
)
from utils.collect.state_collection_registry import register_special_state_collector
from utils.constants import DATA_DIR
from utils.provenance import describe_file, utc_now

BASE_URL = "https://campaignfinance.wi.gov"
TRANSACTIONS_URL = f"{BASE_URL}/api/data-download/transactions"
COMMITTEES_URL = f"{BASE_URL}/api/data-download/committees"
COUNT_URL = f"{BASE_URL}/api/trpc/publicFrontendApi.getTransactionsTotalCount"
USER_AGENT = "climate-cabinet-campaign-finance-tracker cft-collect (python-requests)"
# the site's max_public_data_download_rows; a download with more rows is cut
# off at this many, with a marker row at the end
MAX_DOWNLOAD_ROWS = 99_999
TRUNCATION_MARKER = (
    "Further download stopped because of the max public data download rows limit"
)
TRANSACTION_TYPES = {1: "receipts", 2: "disbursements", 3: "conduit_contributions"}
COMMITTEES_FILE_NAME = "committees.csv"
EARLIEST_YEAR = 2008
# amounts a single day over the limit is split at, smallest first; amounts
# are in dollars and cents, so the halves are <= value and >= value + 0.01
AMOUNT_SPLITS = (10, 20, 25, 50, 100, 200, 250, 500, 1000, 2500, 5000)
CENT = 0.01
REQUEST_TIMEOUT = 600
# What can go wrong with one year without meaning the other years will fail
_YEAR_ERRORS = (DownloadError, requests.RequestException, OSError)


@dataclass(frozen=True)
class TransactionQuery:
    """One request to the transactions endpoint: a type, a date range, amounts

    Attributes:
        transaction_type: Site type id (a key of TRANSACTION_TYPES).
        date_from: First transaction date, inclusive.
        date_to: Last transaction date, inclusive.
        amount_from: Smallest amount, inclusive, or None for no bound.
        amount_to: Largest amount, inclusive, or None for no bound.
    """

    transaction_type: int
    date_from: datetime.date
    date_to: datetime.date
    amount_from: float | None = None
    amount_to: float | None = None

    def params(self) -> dict:
        """The filter the site expects, as sent in queryParams or input"""
        params = {
            "dateFrom": self.date_from.isoformat(),
            "dateTo": self.date_to.isoformat(),
            "transactionType": [self.transaction_type],
        }
        if self.amount_from is not None:
            params["amountFrom"] = self.amount_from
        if self.amount_to is not None:
            params["amountTo"] = self.amount_to
        return params

    def file_name(self) -> str:
        """Name of the file the query's rows are saved in"""
        name = f"{TRANSACTION_TYPES[self.transaction_type]}_{self.date_from}_{self.date_to}"
        if self.amount_from is not None or self.amount_to is not None:
            low = "0" if self.amount_from is None else f"{self.amount_from:g}"
            high = "max" if self.amount_to is None else f"{self.amount_to:g}"
            name += f"_amount_{low}_{high}"
        return name + ".csv"

    def halves(self) -> list[TransactionQuery]:
        """Split the query in two, by date if it spans more than a day, else by amount

        Returns:
            Two queries that together cover this one, or an empty list if a
            single day can't be split further (no amount in AMOUNT_SPLITS lies
            strictly inside its amount bounds).
        """
        if self.date_from < self.date_to:
            days = (self.date_to - self.date_from).days
            middle = self.date_from + datetime.timedelta(days=days // 2)
            return [
                replace(self, date_to=middle),
                replace(self, date_from=middle + datetime.timedelta(days=1)),
            ]
        low = self.amount_from if self.amount_from is not None else float("-inf")
        high = self.amount_to if self.amount_to is not None else float("inf")
        for split in AMOUNT_SPLITS:
            if low < split < high:
                return [
                    replace(self, amount_to=float(split)),
                    replace(self, amount_from=split + CENT),
                ]
        return []


def plan_queries(
    count: Callable[[TransactionQuery], int],
    query: TransactionQuery,
    max_rows: int = MAX_DOWNLOAD_ROWS,
) -> list[TransactionQuery]:
    """Split a query until each part has at most max_rows transactions

    Args:
        count: Returns how many transactions a query matches.
        query: The query to split.
        max_rows: Most rows one download may have.

    Returns:
        Queries covering query, in date order, each with 1 to max_rows
        transactions. A query matching nothing is left out.

    Raises:
        DownloadError: if a single day has more than max_rows transactions
            and can't be split by amount.
    """
    n_rows = count(query)
    if n_rows == 0:
        return []
    if n_rows <= max_rows:
        return [query]
    halves = query.halves()
    if not halves:
        raise DownloadError(
            f"{n_rows} {TRANSACTION_TYPES[query.transaction_type]} on"
            f" {query.date_from} (amounts {query.amount_from} to {query.amount_to})"
            f" is more than the site's download limit of {max_rows} rows and the"
            " day can't be split further by amount"
        )
    return [part for half in halves for part in plan_queries(count, half, max_rows)]


def year_date_range(
    year: int, start_date: datetime.date | None, end_date: datetime.date | None
) -> tuple[datetime.date, datetime.date]:
    """The part of a year inside the requested dates

    Args:
        year: The year.
        start_date: First date wanted, or None for the start of the year.
        end_date: Last date wanted, or None for the end of the year.

    Returns:
        First and last date to fetch for the year.
    """
    first = datetime.date(year, 1, 1)
    last = datetime.date(year, 12, 31)
    if start_date is not None:
        first = max(first, start_date)
    if end_date is not None:
        last = min(last, end_date)
    return first, last


def check_transactions_csv(path: Path) -> int:
    """Refuse a download that isn't the transactions CSV or was cut off

    Args:
        path: The downloaded file.

    Returns:
        The number of data rows.

    Raises:
        DownloadError: if the file isn't a CSV whose first column is ID, or
            its last row is the site's cut-off marker.
    """
    n_rows = 0
    last_row = None
    with path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.reader(file)
        header = next(reader, None)
        if not header or header[0] != "ID":
            raise DownloadError(
                "Expected a transactions CSV with an ID column, but the file"
                f" starts with {str(header)[:80]!r}"
            )
        for row in reader:
            n_rows += 1
            last_row = row
    if last_row and any(TRUNCATION_MARKER in cell for cell in last_row):
        raise DownloadError(
            f"The download was cut off at the site's limit after {n_rows - 1} rows"
        )
    return n_rows


def check_committees_csv(path: Path) -> None:
    """Refuse a download that isn't the committees CSV

    Args:
        path: The downloaded file.

    Raises:
        DownloadError: if the first line doesn't start with "Registrant ID".
    """
    with path.open("rb") as file:
        first_line = file.readline(4096)
    header = first_line.decode("utf-8", errors="replace").lstrip("﻿").strip()
    if not header.startswith("Registrant ID,"):
        raise DownloadError(
            "Expected a committees CSV starting with 'Registrant ID', but the"
            f" file starts with {header[:60]!r}"
        )


def _parse_date(value: str | datetime.date | None) -> datetime.date | None:
    """Read a YYYY-MM-DD date from the command line, or pass a date through"""
    if value is None or isinstance(value, datetime.date):
        return value
    return datetime.date.fromisoformat(str(value))


def _count_transactions(session: requests.Session, query: TransactionQuery) -> int:
    """Ask the site how many transactions match a query

    Args:
        session: Session with the User-Agent header set.
        query: The query.

    Returns:
        The count.

    Raises:
        DownloadError: if the site answers with an error or without a count.
    """
    response = session.get(
        COUNT_URL,
        params={"input": json.dumps({"json": query.params()})},
        timeout=REQUEST_TIMEOUT,
    )
    if response.status_code != HTTPStatus.OK:
        raise DownloadError(
            f"{COUNT_URL} returned {response.status_code} {response.reason}"
            f" for {query.params()}"
        )
    try:
        return int(response.json()["result"]["data"]["json"])
    except (ValueError, KeyError, TypeError) as error:
        raise DownloadError(
            f"{COUNT_URL} gave no count for {query.params()}: {response.text[:200]}"
        ) from error


def _download(
    session: requests.Session,
    url: str,
    params: dict,
    path: Path,
    output_directory: Path,
    check: Callable[[Path], None],
) -> dict:
    """Download one CSV, checking it before it replaces an earlier file

    Args:
        session: Session with the User-Agent header set.
        url: Endpoint.
        params: The filter, sent as queryParams.
        path: Where to save the file.
        output_directory: The state's raw data directory, for the record.
        check: Raises if the body is not what was expected.

    Returns:
        The download record (see utils.collect.downloads.save_response), with
        the filter under "query".

    Raises:
        DownloadError: if the site answers with an error or check rejects
            the body.
    """
    retrieved_at = utc_now()
    with session.get(
        url,
        params={"queryParams": json.dumps(params)},
        stream=True,
        timeout=REQUEST_TIMEOUT,
    ) as response:
        if response.status_code != HTTPStatus.OK:
            raise DownloadError(
                f"{url} returned {response.status_code} {response.reason}"
                f" for {params}"
            )
        record = save_response(
            response, path, output_directory, retrieved_at=retrieved_at, check=check
        )
    record["query"] = params
    return record


def _download_year(
    session: requests.Session,
    year: int,
    queries: list[TransactionQuery],
    expected_rows: dict[TransactionQuery, int],
    output_directory: Path,
) -> None:
    """Download a year's transaction files into place and log them

    The files are downloaded into a staging folder and moved into the year's
    folder only when all of them succeeded, replacing the files an earlier
    download put there, so a failure leaves the earlier files as they were.

    Args:
        session: Session with the User-Agent header set.
        year: The year.
        queries: What to download, from plan_queries.
        expected_rows: Count the site gave for each query when it was planned.
        output_directory: The state's raw data directory.
    """
    records = []

    def extract(staging: Path) -> None:
        for query in queries:
            rows = {}

            def check(path: Path, rows: dict = rows) -> None:
                rows["n"] = check_transactions_csv(path)

            record = _download(
                session,
                TRANSACTIONS_URL,
                query.params(),
                staging / query.file_name(),
                output_directory,
                check,
            )
            record["expected_rows"] = expected_rows[query]
            record["rows"] = rows["n"]
            if rows["n"] != expected_rows[query]:
                print(
                    f"{query.file_name()} has {rows['n']} rows; the site counted"
                    f" {expected_rows[query]} when the download was planned"
                )
            records.append((query.file_name(), record))

    year_directory = output_directory / str(year)
    replace_extracted_files(year_directory, output_directory, extract)
    for file_name, record in records:
        final_path = year_directory / file_name
        description = describe_file(final_path, relative_to=output_directory)
        record["path"] = description["path"]
        record["extracted"] = [description]
        append_download_record(output_directory, record)


@register_special_state_collector("wi")
def download_WI_data(
    start_year: int | None = None,
    end_year: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    output_directory: Path | None = None,
) -> None:
    """Download Wisconsin's registrants and transactions to a local directory

    Args:
        start_year: First year of transactions to fetch. Defaults to
            EARLIEST_YEAR (2008; only 603 transactions are dated earlier).
        end_year: Last year to fetch. Defaults to the current year.
        start_date: First transaction date to fetch, YYYY-MM-DD. Overrides
            start_year.
        end_date: Last transaction date to fetch, YYYY-MM-DD. Overrides
            end_year.
        output_directory: Where to save the files. Defaults to data/raw/wi.

    Modifies:
        Saves committees.csv and, for each year, the year's receipts,
        disbursements and conduit contributions split into files of at most
        MAX_DOWNLOAD_ROWS rows under <year>/. A year's files replace the files
        an earlier download extracted there. Each download is logged in
        output_directory/_downloads.jsonl with its filter, the count the site
        gave when it was planned, and the rows it holds.

    Raises:
        DownloadError: after every year has been tried, if the committees
            file or any year could not be downloaded in full. The error names
            each one. A year is not written at all when any of its files fails.
    """
    if output_directory is None:
        output_directory = DATA_DIR / "raw" / "wi"
    else:
        output_directory = Path(output_directory).resolve()
    start_date = _parse_date(start_date)
    end_date = _parse_date(end_date)
    if start_date is not None:
        start_year = start_date.year
    if end_date is not None:
        end_year = end_date.year
    if start_year is None:
        start_year = EARLIEST_YEAR
    if end_year is None:
        end_year = datetime.datetime.now().year

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    failures = []

    try:
        record = _download(
            session,
            COMMITTEES_URL,
            {},
            output_directory / COMMITTEES_FILE_NAME,
            output_directory,
            check_committees_csv,
        )
        append_download_record(output_directory, record)
    except _YEAR_ERRORS as error:
        print(f"Could not collect Wisconsin committees: {error}")
        failures.append(f"{COMMITTEES_FILE_NAME}: {error}")

    for year in tqdm(
        range(start_year, end_year + 1), desc="Downloading WI finance data"
    ):
        try:
            first, last = year_date_range(year, start_date, end_date)
            expected_rows = {}

            def count(
                query: TransactionQuery, expected_rows: dict = expected_rows
            ) -> int:
                expected_rows[query] = _count_transactions(session, query)
                return expected_rows[query]

            queries = [
                query
                for transaction_type in TRANSACTION_TYPES
                for query in plan_queries(
                    count,
                    TransactionQuery(transaction_type, first, last),
                    MAX_DOWNLOAD_ROWS,
                )
            ]
            if not queries:
                print(f"Wisconsin has no transactions dated {first} to {last}")
                continue
            _download_year(session, year, queries, expected_rows, output_directory)
        except _YEAR_ERRORS as error:
            print(f"Could not collect Wisconsin data for {year}: {error}")
            failures.append(f"{year}: {error}")
    if failures:
        raise DownloadError(
            f"Wisconsin data for {len(failures)} item(s) could not be collected:\n"
            + "\n".join(failures)
        )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--start_year", type=int, default=None, help="Start year")
    parser.add_argument("--end_year", type=int, default=None, help="End year")
    parser.add_argument("--start_date", default=None, help="First date YYYY-MM-DD")
    parser.add_argument("--end_date", default=None, help="Last date YYYY-MM-DD")
    parser.add_argument(
        "--output_directory",
        type=str,
        default=None,
        help="Output directory for downloaded data. Defaults to DATA_DIR/raw/wi",
    )
    args = parser.parse_args()
    download_WI_data(
        args.start_year,
        args.end_year,
        args.start_date,
        args.end_date,
        args.output_directory,
    )
