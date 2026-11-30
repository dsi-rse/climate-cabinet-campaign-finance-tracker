"""Collect New Jersey campaign finance data from ELEC's search system

Where the data comes from
-------------------------
New Jersey's Election Law Enforcement Commission (ELEC) publishes itemized
contributions, expenditures and the list of filing entities (candidates,
joint candidates committees, PACs and party committees) through its "ELEC
Reports and Data Search System", https://www.njelecefilesearch.com/. Every
table on that site is a server-side DataTables grid: the page's own
JavaScript POSTs a form-encoded DataTables request (draw, columns[i][data],
start, length, ...) with ELEC's filter fields to a JSON endpoint under /api/
and renders the rows it gets back. This module makes the same requests, one
election year at a time, and writes the rows to CSV:

- ``<year>/contributions_<year>.csv`` from
  ``POST /api/VWContributionDetail/GetContBitsDataByObject``, the grid behind
  https://www.njelecefilesearch.com/SearchContributionInteractive
- ``<year>/expenditures_<year>.csv`` from
  ``POST /api/VWExpenseDetail/GetBitsDataByObject``, the grid behind
  https://www.njelecefilesearch.com/SearchExpenseInteractive
- ``<year>/entities_<year>.csv`` from ``POST /api/VWEntity/Entities20``, the
  grid behind https://www.njelecefilesearch.com/SearchEntityList (candidates,
  ``NONPACOnly=true``) and /SearchPACList (PACs and parties,
  ``NONPACOnly=false``)

The CSV columns are the JSON keys the site's grids request, in the grids'
order (see the ``columns`` of each grid below), plus ``ELECTION_YEAR``, the
election year the rows were requested for, and for entities ``ENTITY_LIST``
(``candidate`` or ``pac``). The standardize config ``nj.yaml`` reads these
files by position, so a change here is a change there.

ELEC's older bulk downloads
(https://www.elec.nj.gov/publicinformation/contrib_quickdownload.htm:
All_GUB_Text.zip, All_LEG_Text.zip, All_CW_Text.zip, All_PAC_Text.zip under
https://www.elec.nj.gov/download/Data/) hold contributions only and were last
rebuilt in 2016 and 2017, and www.elec.nj.gov answers every non-browser
request, static files included, with an Incapsula bot-protection challenge
page, so they are not used. The "Download Data - 65000 Max." button on the
search pages serves the same rows as the grid through
``/api/.../DownlodDataCSV`` with the same cap; the grid is paged instead.

Data notes
----------
- ``ElectionYears`` is the election a report belongs to, not the calendar year
  of the transaction: a contribution to a 2025 governor's race may be dated
  2024 or 2026. The CSV keeps both: ``ELECTION_YEAR`` and the row's own date.
- The transaction grids take a year but no entity id. The pages send
  ``ENTITY_S`` empty and scope on ``EntityName`` + ``ElectionYears``; a blank
  ``EntityName`` returns every row of the year. ``ElectionYears`` must be a
  single year (a blank or a list is rejected by the server).
- A year is one query paged with ``start``/``length``. A year that reports
  more than ``SPLIT_THRESHOLD`` rows is split into ``DateFrom``/``DateTo``
  windows whose outer ends stay blank, so rows dated outside the election
  year are not lost. If a split does not reduce the count (the date filter
  is being ignored), the window is paged straight through instead.
- ELEC issues an entity id (``ENTITY_S``) per entity per election, so one
  committee has one id for each election it filed for. Expenditure rows
  carry the filer's ``ENTITY_S``; contribution rows carry ``CONTRIB_S``, an
  id of the contributor, and name the recipient only in ``CAND_NAME``.
- The grids carry no amendment or superseded marker. ELEC's disclaimer says
  the search shows the most recent information filed, so an amended row
  replaces the original rather than appearing beside it.
- Expenditures are missing for several early election years (2000, 2002,
  2003 and 2004 return none) although those years have tens of thousands of
  contributions; an empty year writes no file.
- The data refreshes on business-day mornings (Eastern time).
"""

from __future__ import annotations

import csv
import datetime
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http import HTTPStatus
from pathlib import Path

import requests
from tqdm import tqdm

from utils.collect.downloads import DownloadError, append_download_record
from utils.collect.state_collection_registry import register_special_state_collector
from utils.constants import DATA_DIR
from utils.provenance import PARTIAL_DOWNLOAD_SUFFIX, describe_file, utc_now

BASE_URL = "https://www.njelecefilesearch.com"
# The earliest election year the search system holds itemized rows for (the
# 1999 primary). An empty year costs a few requests and writes no file, so an
# earlier start is harmless.
EARLIEST_YEAR = 1999
# Rows per page. The site's grids page by 10, 25, 50 or 100; the handler
# honours larger lengths.
PAGE_SIZE = 5000
# A window reporting more rows than this is split by date before it is paged.
# ELEC's own export stops at 65,000 rows; this keeps each query well under.
SPLIT_THRESHOLD = 50_000
MAX_SPLIT_DEPTH = 8
# Guards against a handler that ignores `start` and returns page one forever
MAX_PAGES = 400
REQUEST_DELAY_SECONDS = 0.25
REQUEST_TIMEOUT_SECONDS = 300
# ELEC returns an occasional transient 500; a request is retried this many
# times before the year is failed
RETRIES = 3
RETRY_WAIT_SECONDS = 5.0
DATE_FORMAT = "%m/%d/%Y"
# How far a window's unstated outer ends are assumed to reach when choosing a
# midpoint to split at. Only the midpoint is sent; the outer ends stay blank.
YEARS_BEFORE_ELECTION = 5
YEARS_AFTER_ELECTION = 2
ELECTION_YEAR_COLUMN = "ELECTION_YEAR"
ENTITY_LIST_COLUMN = "ENTITY_LIST"
ENTITY_LISTS = {"candidate": "true", "pac": "false"}  # NONPACOnly


@dataclass(frozen=True)
class Grid:
    """One of the site's DataTables grids

    Args:
        name: Stem of the CSV the grid's rows are written to.
        endpoint: Path of the JSON endpoint under BASE_URL.
        page: Path of the page whose grid this is; sent as the Referer, as
            the browser would.
        columns: (data, name) pairs the page requests, in its order. `data`
            is the key on each returned JSON row and the CSV column; `name`
            is the database column the server sorts and searches by. They
            differ for two columns of the contribution grid.
        filters: ELEC's own filter fields with the values the page sends
            when every field is left blank. The page sends every field on
            every search, so every field is sent here too.
        splittable: Whether the grid takes DateFrom and DateTo.
    """

    name: str
    endpoint: str
    page: str
    columns: tuple[tuple[str, str], ...]
    filters: dict[str, str] = field(default_factory=dict)
    splittable: bool = True

    @property
    def data_keys(self) -> list[str]:
        """The keys of each returned row, in the grid's column order"""
        return [data for data, _ in self.columns]


CONTRIBUTIONS = Grid(
    name="contributions",
    endpoint="/api/VWContributionDetail/GetContBitsDataByObject",
    page="/SearchContributionInteractive",
    columns=(
        ("CONTRIBUTOR", "CONTRIBUTOR"),
        ("Address", "STREET1"),
        ("EMP_NAME", "EMP_NAME"),
        ("EmployerAddress", "EMP_STREET1"),
        ("OccupationName", "OccupationName"),
        ("CAND_NAME", "CAND_NAME"),
        ("ContributorType", "ContributorType"),
        ("ContributionType", "ContributionType"),
        ("CONT_DATE", "CONT_DATE"),
        ("CONT_AMT", "CONT_AMT"),
        ("CONTRIB_S", "CONTRIB_S"),
    ),
    filters={
        "ENTITY_S": "",
        "EntityName": "",
        "ElectionYears": "",
        "ContributorLastName": "",
        "ContributorFirstName": "",
        "ContributorMI": "",
        "ContributorSuffix": "",
        "ContributorNonIndName": "",
        "EMP_NAME": "",
        "OccupationName": "",
        "DateFrom": "",
        "DateTo": "",
        "AmountFrom": "",
        "AmountTo": "",
    },
)

EXPENDITURES = Grid(
    name="expenditures",
    endpoint="/api/VWExpenseDetail/GetBitsDataByObject",
    page="/SearchExpenseInteractive",
    columns=(
        ("PAYEE", "PAYEE"),
        ("Address", "STREET1"),
        ("CAND_NAME", "CAND_NAME"),
        ("EXPENSE_DESC", "EXPENSE_DESC"),
        ("PAYEE_TYPE", "PAYEE_TYPE"),
        ("CHECK_NUM", "CHECK_NUM"),
        ("CK_DATE", "CK_DATE"),
        ("CK_AMT", "CK_AMT"),
        ("ENTITY_S", "ENTITY_S"),
    ),
    filters={
        "ENTITY_S": "",
        "EntityName": "",
        "ElectionYears": "",
        "PayeeName": "",
        "ExpenseDesc": "",
        "CheckNo": "",
        "DateFrom": "",
        "DateTo": "",
        # the expense page's getCurrency() turns a blank amount into 0
        "AmountFrom": "0",
        "AmountTo": "0",
    },
)

ENTITIES = Grid(
    name="entities",
    endpoint="/api/VWEntity/Entities20",
    page="/SearchEntityList",
    columns=(
        ("ENTITYNAME", "ENTITYNAME"),
        ("LOCATION", "LOCATION"),
        ("OFFICE", "OFFICE"),
        ("PARTY", "PARTY"),
        ("ELECTIONTYPE", "ELECTIONTYPE"),
        ("ELECTIONYEAR", "ELECTIONYEAR"),
        ("ENTITY_S", "ENTITY_S"),
    ),
    filters={
        "NONPACOnly": "true",
        "FirstName": "",
        "LastName": "",
        "MI": "",
        "Suffix": "",
        "NonIndName": "",
        "OfficeCodes": "",
        "PartyCodes": "",
        "LocationCodes": "",
        "ElectionTypeCodes": "",
        "ElectionYears": "",
        "SortColumn": "ElectionYear",
        "SortBy": "desc",
    },
    splittable=False,
)

GRIDS = (ENTITIES, CONTRIBUTIONS, EXPENDITURES)


def csv_columns(grid: Grid) -> list[str]:
    """The header of the CSV a grid's rows are written to"""
    columns = [*grid.data_keys, ELECTION_YEAR_COLUMN]
    if grid is ENTITIES:
        columns.append(ENTITY_LIST_COLUMN)
    return columns


def datatables_request(grid: Grid, start: int, length: int) -> dict[str, str]:
    """The DataTables half of a request body, as the site's grids send it

    Every column is declared searchable and orderable with an empty search,
    ordered by the first column.
    """
    body = {"draw": "1"}
    for i, (data, name) in enumerate(grid.columns):
        body.update(
            {
                f"columns[{i}][data]": data,
                f"columns[{i}][name]": name,
                f"columns[{i}][searchable]": "true",
                f"columns[{i}][orderable]": "true",
                f"columns[{i}][search][value]": "",
                f"columns[{i}][search][regex]": "false",
            }
        )
    body.update(
        {
            "order[0][column]": "0",
            "order[0][dir]": "asc",
            "order[0][name]": grid.columns[0][1],
            "start": str(start),
            "length": str(length),
            "search[value]": "",
            "search[regex]": "false",
        }
    )
    return body


class NewJerseyAPI:
    """The search system's grid endpoints

    Args:
        base_url: The site. Tests point it elsewhere.
        timeout: Seconds to wait for a page. Year-wide queries over a
            multi-million-row table take several seconds each.
    """

    def __init__(
        self, base_url: str = BASE_URL, timeout: float = REQUEST_TIMEOUT_SECONDS
    ) -> None:
        """See the class docstring for the arguments"""
        self.base_url = base_url
        self.timeout = timeout
        self._session: requests.Session | None = None

    @property
    def session(self) -> requests.Session:
        """A session that has loaded the site once, as a browser has before a grid loads"""
        if self._session is None:
            session = requests.Session()
            session.headers.update(
                {
                    "Accept": "application/json, text/javascript, */*; q=0.01",
                    "X-Requested-With": "XMLHttpRequest",
                }
            )
            # the pages set a session cookie before their grids request data
            session.get(self.base_url, timeout=self.timeout).raise_for_status()
            self._session = session
        return self._session

    def fetch_page(
        self, grid: Grid, year: int, start: int, length: int = PAGE_SIZE, **filters: str
    ) -> dict:
        """One page of a grid for one election year

        Args:
            grid: Which grid.
            year: ElectionYears.
            start: Offset of the first row.
            length: Rows to return.
            **filters: ELEC filter fields to set, such as DateFrom and DateTo.

        Returns:
            The DataTables envelope: data (a list of row dicts),
            recordsFiltered and recordsTotal.

        Raises:
            DownloadError: if the server answers with an error status after
                the retries, or with something other than a DataTables
                result (an HTML page, say).
            requests.RequestException: if a request fails.
        """
        body = datatables_request(grid, start, length)
        body.update(grid.filters)
        body["ElectionYears"] = str(year)
        body.update(filters)
        url = self.base_url + grid.endpoint
        headers = {"Referer": self.base_url + grid.page}
        for attempt in range(RETRIES + 1):
            response = self.session.post(
                url, data=body, headers=headers, timeout=self.timeout
            )
            if (
                response.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR
                and attempt < RETRIES
            ):
                time.sleep(RETRY_WAIT_SECONDS * (attempt + 1))
                continue
            break
        if response.status_code != HTTPStatus.OK:
            raise DownloadError(
                f"{url} returned {response.status_code} {response.reason} for"
                f" election year {year} (start {start})"
            )
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise DownloadError(
                f"{url} did not return a DataTables result for election year"
                f" {year} (start {start}); the content type was"
                f" {response.headers.get('Content-Type')}"
            )
        return payload


def _reported_total(payload: dict) -> int:
    """How many rows the server says match the query"""
    for key in ("recordsFiltered", "recordsTotal"):
        value = payload.get(key)
        if value is not None:
            return int(value)
    return len(payload["data"])


def _window_bounds(
    year: int, date_from: str, date_to: str
) -> tuple[datetime.date, datetime.date]:
    """The dates a window is assumed to span, for choosing a midpoint

    A blank end is taken to reach YEARS_BEFORE_ELECTION years before the
    election year or YEARS_AFTER_ELECTION after it. The guess only decides
    where to split; the blank end is still sent blank, so a row dated outside
    the guess is still returned by the outer window.
    """
    if date_from:
        low = datetime.datetime.strptime(date_from, DATE_FORMAT).date()
    else:
        low = datetime.date(year - YEARS_BEFORE_ELECTION, 1, 1)
    if date_to:
        high = datetime.datetime.strptime(date_to, DATE_FORMAT).date()
    else:
        high = datetime.date(year + YEARS_AFTER_ELECTION, 12, 31)
    return low, high


def collect_window(
    api: NewJerseyAPI,
    grid: Grid,
    year: int,
    write_rows: Callable[[list[dict]], None],
    date_from: str = "",
    date_to: str = "",
    depth: int = 0,
    first_page: dict | None = None,
    **filters: str,
) -> int:
    """Write every row of a grid for one year and date window

    The first page is fetched to learn the count. A splittable window with
    more than SPLIT_THRESHOLD rows is halved by date: the lower half is
    probed, and if it reports fewer rows than the whole, each half is
    collected in turn. If it reports as many (the server is ignoring the
    dates) or MAX_SPLIT_DEPTH is reached, the window is paged straight
    through once instead, so no row is written twice.

    Args:
        api: The endpoints.
        grid: Which grid.
        year: ElectionYears.
        write_rows: Called with each page's rows.
        date_from: DateFrom, MM/DD/YYYY, or blank for no lower bound.
        date_to: DateTo, MM/DD/YYYY, or blank for no upper bound.
        depth: How many splits deep this window is.
        first_page: The window's first page, if the caller already has it.
        **filters: Other ELEC filter fields to send on every request.

    Returns:
        How many rows were written.
    """
    if grid.splittable:
        filters = {**filters, "DateFrom": date_from, "DateTo": date_to}
    page = first_page
    if page is None:
        page = api.fetch_page(grid, year, 0, PAGE_SIZE, **filters)
    total = _reported_total(page)
    if grid.splittable and total > SPLIT_THRESHOLD and depth < MAX_SPLIT_DEPTH:
        low, high = _window_bounds(year, date_from, date_to)
        if low < high:
            middle = low + (high - low) // 2
            lower_to = middle.strftime(DATE_FORMAT)
            upper_from = (middle + datetime.timedelta(days=1)).strftime(DATE_FORMAT)
            shared = {
                k: v for k, v in filters.items() if k not in ("DateFrom", "DateTo")
            }
            time.sleep(REQUEST_DELAY_SECONDS)
            lower_page = api.fetch_page(
                grid, year, 0, PAGE_SIZE, **shared, DateFrom=date_from, DateTo=lower_to
            )
            if _reported_total(lower_page) < total:
                written = collect_window(
                    api,
                    grid,
                    year,
                    write_rows,
                    date_from,
                    lower_to,
                    depth + 1,
                    lower_page,
                    **shared,
                )
                time.sleep(REQUEST_DELAY_SECONDS)
                written += collect_window(
                    api,
                    grid,
                    year,
                    write_rows,
                    upper_from,
                    date_to,
                    depth + 1,
                    None,
                    **shared,
                )
                return written
            print(
                f"New Jersey {grid.name} {year}: the server ignored the date"
                f" window {date_from or 'start'} to {lower_to}; paging"
                f" {total} rows straight through"
            )
    rows = page["data"]
    write_rows(rows)
    written = len(rows)
    pages = 1
    while len(rows) >= PAGE_SIZE and written < total and pages < MAX_PAGES:
        time.sleep(REQUEST_DELAY_SECONDS)
        rows = api.fetch_page(grid, year, written, PAGE_SIZE, **filters)["data"]
        write_rows(rows)
        written += len(rows)
        pages += 1
    return written


def collect_year(
    api: NewJerseyAPI, grid: Grid, year: int, output_directory: Path
) -> int:
    """Write one grid's rows for one election year and log the download

    The rows are streamed to a temporary file that replaces
    <year>/<grid>_<year>.csv only when the year is complete. A year with no
    rows writes no file and leaves an earlier file for the year alone.

    Args:
        api: The endpoints.
        grid: Which grid.
        year: ElectionYears.
        output_directory: The state's raw data directory.

    Returns:
        How many rows the year had.

    Raises:
        DownloadError, requests.RequestException: if any page could not be
            fetched. Nothing is written and nothing is logged.
    """
    retrieved_at = utc_now()
    path = output_directory / str(year) / f"{grid.name}_{year}.csv"
    partial = path.with_name(path.name + PARTIAL_DOWNLOAD_SUFFIX)
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = csv_columns(grid)
    unexpected_keys: set[str] = set()
    try:
        with partial.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()

            def writer_for(extra: dict) -> Callable[[list[dict]], None]:
                def write_rows(rows: list[dict]) -> None:
                    for row in rows:
                        unexpected_keys.update(row.keys() - set(columns))
                        writer.writerow({**row, ELECTION_YEAR_COLUMN: year, **extra})

                return write_rows

            if grid is ENTITIES:
                records = 0
                for entity_list, non_pac_only in ENTITY_LISTS.items():
                    records += collect_window(
                        api,
                        grid,
                        year,
                        writer_for({ENTITY_LIST_COLUMN: entity_list}),
                        NONPACOnly=non_pac_only,
                    )
            else:
                records = collect_window(api, grid, year, writer_for({}))
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    if unexpected_keys:
        print(
            f"New Jersey {grid.name} rows for {year} have keys the CSV does not"
            f" keep: {sorted(unexpected_keys)}"
        )
    if records:
        partial.replace(path)
    else:
        partial.unlink()
        print(f"New Jersey has no {grid.name} rows for election year {year}")
    record = {
        "url": api.base_url + grid.endpoint,
        "retrieved_at": retrieved_at,
        "finished_at": utc_now(),
        "query": {"ElectionYears": year},
        "records": records,
    }
    if records:
        record.update(describe_file(path, relative_to=output_directory))
    else:
        record.update({"path": None, "size": 0, "sha256": None})
    append_download_record(output_directory, record)
    return records


def collect_years(
    api: NewJerseyAPI, years: list[int], output_directory: Path
) -> dict[tuple[str, int], int]:
    """Collect every grid for every year, then raise once for any that failed

    Args:
        api: The endpoints.
        years: Election years to collect.
        output_directory: The state's raw data directory.

    Returns:
        Rows written per (grid name, year).

    Raises:
        DownloadError: after every grid and year has been tried, naming each
            that failed.
    """
    output_directory = Path(output_directory)
    counts = {}
    failures = []
    tasks = [(grid, year) for year in years for grid in GRIDS]
    for grid, year in tqdm(tasks, desc="Downloading NJ finance data"):
        try:
            counts[(grid.name, year)] = collect_year(api, grid, year, output_directory)
        except (DownloadError, requests.RequestException, OSError) as error:
            print(f"Could not collect New Jersey {grid.name} for {year}: {error}")
            failures.append(f"{grid.name} {year}: {error}")
    if failures:
        raise DownloadError(
            f"New Jersey data for {len(failures)} grid-year(s) could not be"
            " collected:\n" + "\n".join(failures)
        )
    return counts


@register_special_state_collector("nj")
def download_NJ_data(
    start_year: int | None = None,
    end_year: int | None = None,
    output_directory: Path | None = None,
) -> None:
    """Download New Jersey entities, contributions and expenditures by election year

    Args:
        start_year: First election year to collect. Defaults to EARLIEST_YEAR.
        end_year: Last election year to collect. Defaults to next year, since
            committees for next year's election file during this one.
        output_directory: Where to write. Defaults to DATA_DIR/raw/nj.

    Modifies:
        Writes <year>/entities_<year>.csv, <year>/contributions_<year>.csv
        and <year>/expenditures_<year>.csv under output_directory and logs
        each in output_directory/_downloads.jsonl.

    Raises:
        DownloadError: after every grid and year has been tried, if any
            could not be collected.
    """
    if output_directory is None:
        output_directory = DATA_DIR / "raw" / "nj"
    else:
        output_directory = Path(output_directory).resolve()
    if start_year is None:
        start_year = EARLIEST_YEAR
    if end_year is None:
        end_year = datetime.datetime.now().year + 1
    collect_years(
        NewJerseyAPI(), list(range(start_year, end_year + 1)), output_directory
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--start_year", type=int, default=None, help="Start year YYYY")
    parser.add_argument("--end_year", type=int, default=None, help="End year YYYY")
    parser.add_argument(
        "--output_directory",
        type=str,
        default=None,
        help="Output directory for downloaded data. Defaults to DATA_DIR/raw/nj",
    )
    arguments = parser.parse_args()
    download_NJ_data(
        arguments.start_year, arguments.end_year, arguments.output_directory
    )
