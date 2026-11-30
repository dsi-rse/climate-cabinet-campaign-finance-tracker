"""Download Virginia campaign finance data

Data comes from the Virginia Department of Elections' bulk campaign finance
export, a plain directory listing at
https://apps.elections.virginia.gov/SBE_CSV/CF/ with one folder per period:

- ``1999`` to ``2011``: one folder per report year, exported in 2018 from the
  Department's pre-COMET system. Each holds ``Schedule<X>.csv`` (candidate
  committees) and ``Schedule<X>_PAC.csv`` (PACs, party and referendum
  committees) for schedules A to I. There is no ``ScheduleA.csv`` in any of
  these years, so candidate committees' itemized contributions before 2012 are
  not in the export at all (``ScheduleA_PAC.csv`` holds PACs' and parties'
  contributions only). Several files changed layout between years; see
  ``src/utils/standardize/finance/config/va.yaml``.
- ``2012_03`` onward: one folder per month of submission, exported nightly
  from COMET (the Committee Electronic Tracking system filers use since 2012,
  https://cf.elections.virginia.gov/). Each holds ``Report.csv`` (one row per
  report submitted that month, including amendments of earlier reports) and
  ``ScheduleA.csv`` to ``ScheduleI.csv``, whose rows point back to a report
  by ``ReportId``. A month folder is rebuilt every night, so a file can
  change after it was first downloaded.

Schedules: A itemized contributions (over $100 aggregate), B in-kind
contributions, C rebates, refunds and other receipts, D expenditures,
E loans received and repaid, F debts, G and H report totals, I surplus
disposition. The Department's filing guides describe them:
https://www.elections.virginia.gov/candidatepac-info/campaign-finance/

Data notes:
- Each amendment of a report is a new ``ReportId`` whose schedules repeat the
  earlier version's rows, and the earlier version stays in the export; in
  the 2012-2026 ``Report.csv`` files 17% of report rows are versions a later
  amendment replaced. The config documents what is and isn't done about it.
- The server (Akamai) answers 403 to requests whose User-Agent is the
  python-requests or curl default, or includes a URL. A plain product token
  is accepted, which is what this module sends.
- VPAP (https://www.vpap.org/) publishes totals computed from the same
  filings and is the easiest cross-check.
"""

from __future__ import annotations

import datetime
import re
from http import HTTPStatus
from pathlib import Path
from urllib.parse import urljoin

import requests
from tqdm import tqdm

from utils.collect.downloads import (
    DownloadError,
    append_download_record,
    save_response,
)
from utils.collect.state_collection_registry import register_special_state_collector
from utils.constants import DATA_DIR
from utils.provenance import utc_now

BASE_URL = "https://apps.elections.virginia.gov/SBE_CSV/CF/"
EARLIEST_YEAR = 1999
# the server's bot filter rejects the python-requests and curl defaults and
# any agent that includes a URL; a plain product token is accepted
HEADERS = {
    "User-Agent": "climate-cabinet-campaign-finance-tracker/0.1 (campaign finance research)",
    "Accept": "*/*",
}
REQUEST_TIMEOUT = 300
# a period folder: a year (1999-2011) or a year and month (2012_03 onward)
FOLDER_PATTERN = re.compile(r"^(?P<year>\d{4})(?:_(?P<month>\d{2}))?$")
_LINK_PATTERN = re.compile(r"""<a\s[^>]*href\s*=\s*["']?([^"'\s>]+)""", re.IGNORECASE)
_FILE_ERRORS = (DownloadError, requests.RequestException, OSError)


def parse_listing(html: str) -> list[str]:
    """Names linked from a directory listing page

    Args:
        html: The listing page.

    Returns:
        The last path component of each linked path, in page order, with
        folders keeping a trailing slash: ["1999/", "2012_03/", "Report.csv"].
        The link to the parent directory is left out.
    """
    names = []
    for href in _LINK_PATTERN.findall(html):
        path = href.split("?")[0]
        is_folder = path.endswith("/")
        name = path.rstrip("/").rsplit("/", 1)[-1]
        if not name or (is_folder and not FOLDER_PATTERN.match(name)):
            continue
        names.append(name + "/" if is_folder else name)
    return names


def folder_year(name: str) -> int | None:
    """The year a period folder covers, or None if the name isn't a period

    Args:
        name: A folder name such as "2005" or "2024_01", with or without a
            trailing slash.

    Returns:
        2005 and 2024 for the examples; None for "_archives" or "Report.csv".
    """
    match = FOLDER_PATTERN.match(name.rstrip("/"))
    return int(match.group("year")) if match else None


def select_folders(
    names: list[str], start_year: int | None = None, end_year: int | None = None
) -> list[str]:
    """The period folders in a listing that fall in a year range

    Args:
        names: Names from parse_listing.
        start_year: First year to keep. None keeps from the earliest.
        end_year: Last year to keep. None keeps through the latest.

    Returns:
        Folder names without the trailing slash, sorted, so that "2011" comes
        before "2012_03" and "2024_01" before "2024_02".
    """
    kept = []
    for name in names:
        year = folder_year(name)
        if year is None or not name.endswith("/"):
            continue
        if start_year is not None and year < start_year:
            continue
        if end_year is not None and year > end_year:
            continue
        kept.append(name.rstrip("/"))
    return sorted(set(kept))


def _get(url: str, stream: bool = False) -> requests.Response:
    """GET a URL and insist on a 200

    Args:
        url: What to fetch.
        stream: Passed to requests, for file bodies.

    Returns:
        The response. The caller closes it (use it as a context manager).

    Raises:
        DownloadError: on any status other than 200. The server returns 403
            for a user agent its filter rejects and 404 for a missing file.
        requests.RequestException: if the request fails.
    """
    response = requests.get(
        url, headers=HEADERS, timeout=REQUEST_TIMEOUT, stream=stream
    )
    if response.status_code != HTTPStatus.OK:
        response.close()
        raise DownloadError(f"{url} returned {response.status_code} {response.reason}")
    return response


def _check_is_csv(path: Path, url: str) -> None:
    """Reject a download whose body is an HTML page rather than a CSV file

    Args:
        path: The complete download.
        url: Where it came from, for the error.

    Raises:
        DownloadError: if the file starts like an HTML document. The server
            sends its error pages as HTML, and a listing page is HTML too.
    """
    with path.open("rb") as file:
        head = file.read(64).lstrip(b"\xef\xbb\xbf").lstrip()
    if head[:1] == b"<":
        raise DownloadError(f"{url} is an HTML page, not a CSV file")


def _download_file(url: str, path: Path, output_directory: Path) -> None:
    """Download one CSV file, replace the earlier copy and log it

    Args:
        url: The file's URL.
        path: Where to write it.
        output_directory: The state's raw data directory, which holds the
            download log.
    """
    retrieved_at = utc_now()
    with _get(url, stream=True) as response:
        record = save_response(
            response,
            path,
            output_directory,
            retrieved_at=retrieved_at,
            check=lambda partial: _check_is_csv(partial, url),
        )
    append_download_record(output_directory, record)


@register_special_state_collector("va")
def download_VA_data(
    start_year: int | None = None,
    end_year: int | None = None,
    output_directory: Path | None = None,
) -> None:
    """Download Virginia's bulk campaign finance CSV files

    Args:
        start_year: First period folder year to download. Defaults to 1999.
            For the monthly folders (2012 onward) the year is the year the
            reports were submitted, not the year of the transactions.
        end_year: Last period folder year to download. Defaults to this year.
        output_directory: Where to write the files. Defaults to
            DATA_DIR/raw/va.
    Modifies:
        Writes every CSV file of every period folder in the range to
        output_directory/<folder>/<file>, replacing an earlier copy of the
        same file, and logs each download in output_directory/_downloads.jsonl
        with the server's Last-Modified and ETag.

    Raises:
        DownloadError: if the directory listing can't be read, or, after every
            file has been tried, if any file could not be downloaded. The
            error names each file that failed.
        requests.RequestException: if the request for the listing fails.
    """
    if output_directory is None:
        output_directory = DATA_DIR / "raw" / "va"
    else:
        output_directory = Path(output_directory).resolve()
    if start_year is None:
        start_year = EARLIEST_YEAR
    if end_year is None:
        end_year = datetime.datetime.now().year

    with _get(BASE_URL) as response:
        folders = select_folders(parse_listing(response.text), start_year, end_year)
    if not folders:
        raise DownloadError(
            f"{BASE_URL} lists no period folder between {start_year} and {end_year}"
        )

    failures = []
    for folder in tqdm(folders, desc="Downloading VA finance data"):
        folder_url = urljoin(BASE_URL, folder + "/")
        try:
            with _get(folder_url) as response:
                files = [
                    name
                    for name in parse_listing(response.text)
                    if name.lower().endswith(".csv")
                ]
        except _FILE_ERRORS as error:
            failures.append(f"{folder}/: {error}")
            continue
        for name in files:
            try:
                _download_file(
                    urljoin(folder_url, name),
                    output_directory / folder / name,
                    output_directory,
                )
            except _FILE_ERRORS as error:
                print(f"Could not collect {folder}/{name}: {error}")
                failures.append(f"{folder}/{name}: {error}")
    if failures:
        raise DownloadError(
            f"Virginia data for {len(failures)} file(s) could not be collected:\n"
            + "\n".join(failures)
        )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Download Virginia campaign finance data"
    )
    parser.add_argument(
        "--start_year", type=int, default=None, help="First folder year"
    )
    parser.add_argument("--end_year", type=int, default=None, help="Last folder year")
    parser.add_argument(
        "--output_directory",
        type=str,
        default=None,
        help="Output directory for downloaded data. Defaults to DATA_DIR/raw/va",
    )
    args = parser.parse_args()
    download_VA_data(args.start_year, args.end_year, args.output_directory)
