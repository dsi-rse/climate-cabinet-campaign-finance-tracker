"""Download Georgia campaign finance data

Georgia's filings are published by the Georgia Government Transparency and
Campaign Finance Commission (https://ethics.ga.gov), which has run three
systems. Each keeps its own data and the commission links to all three from
https://ethics.ga.gov/records-search-all/:

1. PeachFile, filings from 2026 (https://peachfile.ethics.ga.gov; the old
   efile.ethics.ga.gov address redirects here). Its public "Data Download"
   page offers one CSV per filing year for contributions (code TCON:
   contributions, loans and interest), expenditures (TEXP: expenditures and
   independent expenditures) and investments (TINVT), rebuilt nightly, and a
   data key PDF for each. The page is an Angular app over a JSON API; the
   collector calls the same endpoints the page does:
   - POST https://api-peachfile.ethics.ga.gov/api/PublicFiledReportAndDownload/GetDataDownloadDetails
     lists the three file types with the filing years each offers.
   - POST .../api/ExportPublicData/GetExportPublicDownloadData with
     {"transactionTypeCode": "TCON", "type": "CSV", "filingYear": "2026"}
     returns the CSV. A year with no filings returns the header alone.
   - POST .../api/PublicFiledReportAndDownload/DownloadFileTemplate/?transactionTypeCode=TCON
     returns the data key PDF.
   The 2025 files hold only what was filed through PeachFile for 2025
   reports (32,635 contribution rows against 595,296 for 2026 as of
   2026-11-30); the listing also names years with no rows (2018, 2027-2030).
2. The "EFile" system, filings from 2022 through 2025
   (https://recordsearch.ethics.ga.gov). It is the same application with the
   same data download page, but its export endpoint
   (https://api-recordsearch.ethics.ga.gov/api/ExportPublicData/GetExportPublicDownloadData)
   answered every request with HTTP 406 and an empty body on 2026-11-30, for
   every year and type, so nothing is collected from it. Those years are
   also not in the legacy search below.
3. The legacy system, filings from 2005 through 2021
   (https://media.ethics.ga.gov/search/Campaign/). Its contribution and
   expenditure searches take a received-date range and their results pages
   have an export button. The contribution export is a CSV; the expenditure
   export is an HTML table served as an .xls attachment, which the collector
   converts to a CSV with the same columns (the served file is kept under
   _archives). A whole year exports in one request (2020: 400,994
   contribution rows, 93 MB, about two minutes), and no cap was seen.

Files are written as <year>/contributions.csv, expenditures.csv and
investments.csv (PeachFile) and <year>/legacy_contributions.csv and
legacy_expenditures.csv (legacy), with the data keys under data_keys/.
Each download is logged in _downloads.jsonl (see utils.collect.downloads).

Data notes:
- A PeachFile file's year is the year of the report, so it reaches back into
  the previous year; a legacy file's year is the year the money was received
  or paid, because that is what the search filters on.
- PeachFile exports do not quote fields that contain a line break, so a few
  records per file are split across lines (see the comments in
  standardize/finance/config/ga.yaml). The files are kept as served.
- Contributions under $100 need not be itemized in Georgia and appear in the
  PeachFile files as "Unitemized Contribution" rows with no contributor.
- The commission's own figures for a filer are on its public profile pages
  (https://peachfile.ethics.ga.gov/public/cf/publiccandidate) for
  cross-checking.
"""

from __future__ import annotations

import csv
import datetime
import html
import re
from html.parser import HTMLParser
from http import HTTPStatus
from pathlib import Path

import requests
from tqdm import tqdm

from utils.collect.downloads import (
    DownloadError,
    add_extracted_files,
    append_download_record,
    archive_path,
    save_response,
)
from utils.collect.state_collection_registry import register_special_state_collector
from utils.constants import DATA_DIR
from utils.provenance import utc_now

PEACHFILE_API = "https://api-peachfile.ethics.ga.gov/api"
PEACHFILE_LISTING_URL = (
    f"{PEACHFILE_API}/PublicFiledReportAndDownload/GetDataDownloadDetails"
)
PEACHFILE_EXPORT_URL = f"{PEACHFILE_API}/ExportPublicData/GetExportPublicDownloadData"
PEACHFILE_DATA_KEY_URL = (
    f"{PEACHFILE_API}/PublicFiledReportAndDownload/DownloadFileTemplate/"
)
# PeachFile transaction type code to the file name it is saved under
PEACHFILE_FILE_TYPES = {
    "TCON": "contributions",
    "TEXP": "expenditures",
    "TINVT": "investments",
}
PEACHFILE_FIRST_YEAR = 2025
# the first column of every PeachFile CSV; anything else is an error page
_PEACHFILE_HEADER_START = "Filing Entity I"

LEGACY_SEARCH_URL = "https://media.ethics.ga.gov/search/Campaign/"
LEGACY_FIRST_YEAR = 2005
LEGACY_LAST_YEAR = 2021
# legacy search kind to its results page and the query it takes; From and To
# are received dates as MM/DD/YYYY
LEGACY_SEARCHES = {
    "legacy_contributions": (
        "Campaign_ByContributionsearchresults.aspx",
        {
            "Contributor": "",
            "Zip": "",
            "City": "",
            "ContTypeID": "0",
            "PAC": "",
            "Employer": "",
            "Occupation": "",
            "From": None,
            "To": None,
            "Cash": "",
            "InK": "",
            "Filer": "",
            "Candidate": "",
            "Committee": "",
        },
    ),
    "legacy_expenditures": (
        "campaign_ByExpendituresearchresults.aspx",
        {
            "Name": "",
            "ExpTypeID": "0",
            "OccEmp": "",
            "Purpose": "",
            "From": None,
            "To": None,
            "Item": "",
            "Paid": "",
            "Filer": "",
            "Candidate": "",
            "Committee": "",
        },
    ),
}
_LEGACY_EXPORT_BUTTON = "ctl00$ContentPlaceHolder1$Export"
_LEGACY_HIDDEN_INPUT = re.compile(
    r'<input[^>]*type="hidden"[^>]*name="([^"]+)"[^>]*value="([^"]*)"', re.I
)
_LEGACY_NO_RESULTS = "No Results."
_USER_AGENT = "climate-cabinet-campaign-finance-tracker (python-requests)"
_CONNECT_TIMEOUT_SECONDS = 30
_READ_TIMEOUT_SECONDS = 1800
# What can go wrong with one file without meaning the others will fail too
_FILE_ERRORS = (DownloadError, requests.RequestException, OSError, ValueError)


class _NoRows(Exception):
    """A download holds only its header: the system has no rows for the year"""


@register_special_state_collector("ga")
def download_GA_data(
    start_year: int | None = None,
    end_year: int | None = None,
    output_directory: Path | None = None,
) -> None:
    """Download Georgia's files for a range of years to a local directory

    Args:
        start_year: First year wanted. Defaults to the first legacy year, 2005.
        end_year: Last year wanted. Defaults to the current year.
        output_directory: Where to write. Defaults to DATA_DIR/raw/ga.

    Modifies:
        Writes one folder per year under output_directory (see the module
        docstring for the files), the data key PDFs under data_keys/, the
        served legacy expenditure exports under _archives/, and a record of
        each download in _downloads.jsonl. Years before 2022 come from the
        legacy search, years from 2025 from PeachFile; 2022 to 2024 are in
        neither.

    Raises:
        DownloadError: after every file has been tried, if any could not be
            downloaded or converted. The error names each one. A year a
            system has no rows for is skipped, not failed.
    """
    output_directory = (
        DATA_DIR / "raw" / "ga"
        if output_directory is None
        else Path(output_directory).resolve()
    )
    if start_year is None:
        start_year = LEGACY_FIRST_YEAR
    if end_year is None:
        end_year = datetime.datetime.now().year
    years = range(start_year, end_year + 1)

    failures = []
    session = requests.Session()
    session.headers["User-Agent"] = _USER_AGENT

    legacy_years = [year for year in years if year <= LEGACY_LAST_YEAR]
    peachfile_years = [year for year in years if year >= PEACHFILE_FIRST_YEAR]
    if peachfile_years:
        try:
            offered = peachfile_offered_years(session)
        except _FILE_ERRORS as error:
            failures.append(f"PeachFile listing: {error}")
            offered = {code: set(peachfile_years) for code in PEACHFILE_FILE_TYPES}
        for code in PEACHFILE_FILE_TYPES:
            try:
                _download_peachfile_data_key(session, code, output_directory)
            except _FILE_ERRORS as error:
                failures.append(f"PeachFile {code} data key: {error}")

    tasks = [(year, kind) for year in legacy_years for kind in LEGACY_SEARCHES] + [
        (year, code)
        for year in peachfile_years
        for code in PEACHFILE_FILE_TYPES
        if year in offered.get(code, ())
    ]
    for year, kind in tqdm(tasks, desc="Downloading GA finance data"):
        try:
            if kind in LEGACY_SEARCHES:
                _download_legacy_year(session, kind, year, output_directory)
            else:
                _download_peachfile_year(session, kind, year, output_directory)
        except _NoRows:
            print(f"Georgia has no {kind} rows for {year}")
        except _FILE_ERRORS as error:
            print(f"Could not collect Georgia {kind} for {year}: {error}")
            failures.append(f"{year} {kind}: {error}")
    if failures:
        raise DownloadError(
            f"Georgia data for {len(failures)} file(s) could not be collected:\n"
            + "\n".join(failures)
        )


def peachfile_export_request(code: str, year: int) -> dict:
    """The JSON body PeachFile's data download page posts for one file

    Args:
        code: Transaction type code (TCON, TEXP or TINVT).
        year: Filing year.
    """
    return {
        "transactionTypeCode": code,
        "type": "CSV",
        "filingYear": str(year),
        "openInNewTab": False,
    }


def parse_peachfile_listing(listing: dict) -> dict[str, set[int]]:
    """Read which filing years each file type offers from the listing response

    Args:
        listing: Decoded JSON from GetDataDownloadDetails. Each item has a
            transactionTypeCode and a comma-separated "year" string.

    Returns:
        Transaction type code to the years listed for it.

    Raises:
        DownloadError: if the response is not the listing.
    """
    try:
        items = listing["data"]["items"]
    except (KeyError, TypeError) as error:
        raise DownloadError(
            f"PeachFile's data download listing has no data.items: {listing!r}"
        ) from error
    offered = {}
    for item in items:
        years = {
            int(year) for year in str(item.get("year", "")).split(",") if year.strip()
        }
        offered[item.get("transactionTypeCode")] = years
    return offered


def peachfile_offered_years(session: requests.Session) -> dict[str, set[int]]:
    """Ask PeachFile which filing years each file type offers"""
    response = session.post(
        PEACHFILE_LISTING_URL,
        json={"pageNumber": 1, "pageSize": 100},
        timeout=(_CONNECT_TIMEOUT_SECONDS, _READ_TIMEOUT_SECONDS),
    )
    if response.status_code != HTTPStatus.OK:
        raise DownloadError(
            f"{PEACHFILE_LISTING_URL} returned {response.status_code}"
            f" {response.reason}"
        )
    return parse_peachfile_listing(response.json())


def _check_peachfile_csv(path: Path) -> None:
    """Reject a body that is not a PeachFile CSV, and a header-only one

    Raises:
        DownloadError: if the file does not start with the files' first column.
        _NoRows: if it has a header and nothing else.
    """
    with path.open("rb") as file:
        header = file.readline()
        first_row = file.readline()
    if not header.startswith(_PEACHFILE_HEADER_START.encode()):
        raise DownloadError(
            f"the response is not a PeachFile CSV; it starts {header[:80]!r}"
        )
    if not first_row.strip():
        raise _NoRows()


def _download_peachfile_year(
    session: requests.Session, code: str, year: int, output_directory: Path
) -> None:
    """Download one PeachFile CSV to <year>/<name>.csv and log it"""
    retrieved_at = utc_now()
    path = output_directory / str(year) / f"{PEACHFILE_FILE_TYPES[code]}.csv"
    with session.post(
        PEACHFILE_EXPORT_URL,
        json=peachfile_export_request(code, year),
        stream=True,
        timeout=(_CONNECT_TIMEOUT_SECONDS, _READ_TIMEOUT_SECONDS),
    ) as response:
        if response.status_code != HTTPStatus.OK:
            raise DownloadError(
                f"{PEACHFILE_EXPORT_URL} ({code} {year}) returned"
                f" {response.status_code} {response.reason}"
            )
        try:
            record = save_response(
                response,
                path,
                output_directory,
                retrieved_at=retrieved_at,
                check=_check_peachfile_csv,
            )
        except _NoRows:
            # save_response made the year's folder before the body was checked
            if path.parent.is_dir() and not any(path.parent.iterdir()):
                path.parent.rmdir()
            raise
    record["query"] = {"transactionTypeCode": code, "filingYear": year}
    append_download_record(output_directory, record)


def _download_peachfile_data_key(
    session: requests.Session, code: str, output_directory: Path
) -> None:
    """Save the data key PDF describing one file type's columns"""
    retrieved_at = utc_now()
    path = output_directory / "data_keys" / f"{PEACHFILE_FILE_TYPES[code]}_data_key.pdf"
    with session.post(
        PEACHFILE_DATA_KEY_URL,
        params={"transactionTypeCode": code},
        json={},
        stream=True,
        timeout=(_CONNECT_TIMEOUT_SECONDS, _READ_TIMEOUT_SECONDS),
    ) as response:
        if response.status_code != HTTPStatus.OK:
            raise DownloadError(
                f"{PEACHFILE_DATA_KEY_URL} ({code}) returned"
                f" {response.status_code} {response.reason}"
            )
        record = save_response(response, path, output_directory, retrieved_at)
    append_download_record(output_directory, record)


def legacy_results_url(kind: str, year: int) -> tuple[str, dict[str, str]]:
    """The legacy results page and query for a whole year of one search

    Args:
        kind: legacy_contributions or legacy_expenditures.
        year: Year of the received dates to search.

    Returns:
        The page URL and its query string parameters.
    """
    page, query = LEGACY_SEARCHES[kind]
    query = dict(query)
    query["From"] = f"01/01/{year}"
    query["To"] = f"12/31/{year}"
    return LEGACY_SEARCH_URL + page, query


def legacy_export_form(results_page: str) -> dict[str, str] | None:
    """Build the form that presses a legacy results page's Export button

    Args:
        results_page: HTML of the results page.

    Returns:
        The page's hidden ASP.NET fields (view state and the like) plus the
        Export image button's click, or None when the page says it has no
        results and so has no export.
    """
    if _LEGACY_NO_RESULTS in results_page:
        return None
    form = {
        html.unescape(name): html.unescape(value)
        for name, value in _LEGACY_HIDDEN_INPUT.findall(results_page)
    }
    if "__VIEWSTATE" not in form:
        raise DownloadError("the legacy results page has no __VIEWSTATE field")
    form[f"{_LEGACY_EXPORT_BUTTON}.x"] = "1"
    form[f"{_LEGACY_EXPORT_BUTTON}.y"] = "1"
    return form


class _TableRows(HTMLParser):
    """Collect the cell text of every row of the first table in a page"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            text = "".join(self._cell).replace("\xa0", " ").strip()
            self._row.append(text)
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def html_table_to_csv(html_path: Path, csv_path: Path) -> int:
    """Write the first table of an HTML file as a CSV

    The legacy expenditure export is an HTML table served as an .xls file:
    one header row and one row per expenditure, blanks as non-breaking spaces.

    Args:
        html_path: The served file.
        csv_path: CSV to write, with the table's first row as its header.

    Returns:
        The number of data rows written.

    Raises:
        DownloadError: if the file has no table rows, or rows of differing
            lengths (so it is not the export this expects).
    """
    parser = _TableRows()
    parser.feed(html_path.read_text(encoding="utf-8", errors="replace"))
    rows = parser.rows
    if not rows:
        raise DownloadError(f"{html_path} has no table rows")
    widths = {len(row) for row in rows}
    if len(widths) != 1:
        raise DownloadError(
            f"{html_path}: table rows have {sorted(widths)} cells; expected one width"
        )
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    partial = csv_path.with_name(csv_path.name + ".part")
    with partial.open("w", newline="", encoding="utf-8") as file:
        csv.writer(file, lineterminator="\r\n").writerows(rows)
    partial.replace(csv_path)
    return len(rows) - 1


def _download_legacy_year(
    session: requests.Session, kind: str, year: int, output_directory: Path
) -> None:
    """Export one year of a legacy search to <year>/<kind>.csv and log it

    Loads the results page for the year, then posts its Export button. The
    contribution export is saved as served; the expenditure export (an HTML
    table) is kept under _archives and converted to a CSV.

    Raises:
        _NoRows: if the results page says there are no results.
        DownloadError: on an HTTP error, a page without the export form, or
            an export that is not the expected table.
    """
    url, query = legacy_results_url(kind, year)
    timeout = (_CONNECT_TIMEOUT_SECONDS, _READ_TIMEOUT_SECONDS)
    page_response = session.get(url, params=query, timeout=timeout)
    if page_response.status_code != HTTPStatus.OK:
        raise DownloadError(
            f"{page_response.url} returned {page_response.status_code}"
            f" {page_response.reason}"
        )
    form = legacy_export_form(page_response.text)
    if form is None:
        raise _NoRows()

    retrieved_at = utc_now()
    year_directory = output_directory / str(year)
    csv_path = year_directory / f"{kind}.csv"
    with session.post(
        page_response.url, data=form, stream=True, timeout=timeout
    ) as response:
        if response.status_code != HTTPStatus.OK:
            raise DownloadError(
                f"export of {page_response.url} returned {response.status_code}"
                f" {response.reason}"
            )
        content_type = response.headers.get("Content-Type", "")
        if kind == "legacy_contributions":
            if "text/csv" not in content_type:
                raise DownloadError(
                    f"export of {page_response.url} is {content_type!r}, not a CSV"
                )
            record = save_response(response, csv_path, output_directory, retrieved_at)
            append_download_record(output_directory, record)
            return
        # the expenditure export is an HTML table named EthicsReportExport.xls
        served_path = archive_path(output_directory, f"{kind}_{year}.xls", retrieved_at)
        record = save_response(response, served_path, output_directory, retrieved_at)
    try:
        html_table_to_csv(served_path, csv_path)
        add_extracted_files(record, [csv_path], output_directory)
    finally:
        # log the download even if conversion fails, since the served file is kept
        append_download_record(output_directory, record)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--start_year", type=int, default=None, help="Start year YYYY")
    parser.add_argument("--end_year", type=int, default=None, help="End year YYYY")
    parser.add_argument(
        "--output_directory",
        type=str,
        default=None,
        help="Output directory for downloaded data. Defaults to DATA_DIR/raw/ga",
    )
    args = parser.parse_args()
    download_GA_data(args.start_year, args.end_year, args.output_directory)
