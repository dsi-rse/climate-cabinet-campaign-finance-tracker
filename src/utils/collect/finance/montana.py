"""Download Montana campaign finance data from the COPP's CERS search

Montana's Commissioner of Political Practices (COPP) publishes campaign
finance reports through the Campaign Electronic Reporting System (CERS),
https://cers-ext.mt.gov/CampaignTracker/. There is no bulk export: the
search page says "there is NOT a way to download or view contribution and
expenditure information for all candidates and committees at one time", and
the Excel "Download" button on a search's results calls
searchResults/prepareDownloadFile, which had not answered after five minutes
for a year's 76,622 candidate contributions (2026-11 test). Montana Free
Press's cers-interface (https://github.com/eidietrich/cers-interface) instead
walks candidates and their reports one at a time.

What does work without a browser is the search itself. The public
contribution and expenditure search forms POST to
searchResults/searchFinancials, and the result tables are server-side
DataTables grids that fetch JSON pages from searchResults/list* endpoints.
The JSON rows are CERS line items (a Schedule A contribution or Schedule B
expenditure) with the other party's entity record nested inside. This
collector gets them two ways and writes one CSV per election year and
filer side:

    <raw>/mt/<election year>/candidate_contributions.csv
    <raw>/mt/<election year>/candidate_expenditures.csv
    <raw>/mt/<election year>/committee_contributions.csv
    <raw>/mt/<election year>/committee_expenditures.csv

- Candidates: the "Contributor (Candidate)" and "Payee (Candidate)" search
  types list every line item of an election year when no name is given
  (76,622 contributions and 19,604 expenditures for 2024), paged from
  listFinancialEntityCandResults.
- Committees: the same search for committees ("Contributor (Committee)",
  "Payee (Committee)") is dropped by the server before it answers ("Remote
  end closed connection without response" after about five minutes, even
  for one amount range), so committees are fetched the way the site's
  "Committee" search type does it: the year's committee list
  (listFinancialCommitteeResults, 98 committees for 2013, 488 for 2024),
  then for each committee a POST to viewFinancialEntities and its rows
  from listViewFinancialEntityResults. Those rows are the committee's
  whole history, whatever year was searched (the 98 committees listed for
  2013 returned 112,044 contributions dated 2010 to 2026), and don't carry
  the committee's name, type or registration year (the page shows them
  from the list). So each committee is fetched once per run, however many
  of the requested years list it, its rows get the committee columns from
  the list, and they are written to the folder of the year in their own
  date (datePaidStr), a row with no date to "undated/". Run the whole
  range of years in one go: a run replaces the year files it writes, with
  rows from the committees the requested years listed.

The CSV columns are the record's fields, flattened, named as CERS names
them (see FIELDS). Phone numbers and e-mail addresses in the entity record
are not kept.

Data notes, from the search pages and the JSON (2026-11):
- A candidate search is for an election year (the cycle the candidate
  registered for), not a calendar year: the 2024 candidate contributions
  run from 2023 into 2025, and 680 of 2013's 685 are dated 2013. The
  candidate files' year folder is the election year searched; the
  committee files' is the transaction's own year (above). Continuing
  committees (independent, party, federal) have electionYear 2000 in the
  committee list, which the site hides; it is written as is.
- The search's "Reporting Date Range" filters on reporting periods, not on
  transaction dates (October 2024 returned 55 of the year's 76,622 rows), so
  it is not used; dates the server can't parse are silently ignored.
- A rejected search answers 200 with the search page again, whose <title>
  says "(search)" instead of "(searchResults)"; a search with no rows
  answers the same way with "No records match the search criteria entered."
- The server is slow (a year-wide candidate search took 40-130 s, and it
  slows further under concurrent requests), so requests are sequential with
  a pause, and a dropped connection is retried.
- Contributions of $35 or less need not be itemized in Montana
  (13-37-229 MCA), so itemized totals understate what a filer received.
- The list endpoints need iSortCol_0 and sSortDir_0 or they answer an error
  page. Column 0 is the checkbox, so rows come in the server's own order,
  which is not quite stable across pages: 15 of the 112,044 rows of 2013's
  committee contributions came back twice, each pair straddling a
  1,000-row page boundary, so about as many rows were presumably missed.
  A transId already written in the same search is skipped and counted,
  and the count is printed and logged.

Each file written is logged as one line in <raw>/mt/_downloads.jsonl (see
utils.collect.downloads) with the search's parameters, how many rows the
server reported and how many were written, how many pages (and committees)
it took, and the file's size and sha256.
"""

from __future__ import annotations

import csv
import datetime
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

import requests

from utils.collect.downloads import DownloadError, append_download_record
from utils.collect.state_collection_registry import register_special_state_collector
from utils.constants import DATA_DIR
from utils.provenance import describe_file, utc_now

BASE_URL = "https://cers-ext.mt.gov/CampaignTracker/public/"
# CERS went live for the 2012 cycle; earlier reports are paper scans
EARLIEST_YEAR = 2012
PAGE_SIZE = 1000
# more than any year's committee list (488 for 2024)
COMMITTEE_LIST_SIZE = 5000
COMMITTEE_LIST = "listFinancialCommitteeResults"
COMMITTEE_ROWS = "listViewFinancialEntityResults"
REQUEST_TIMEOUT = 900
REQUEST_PAUSE = 1.0
RETRIES = 3
RETRY_WAIT = 30
_TITLE = re.compile(r"<title>([^<]*)</title>", re.IGNORECASE)
_NO_RECORDS = "No records match the search criteria entered."
_DATE = re.compile(r"^\d{2}/\d{2}/(\d{4})$")
UNDATED = "undated"
T = TypeVar("T")


@dataclass(frozen=True)
class Search:
    """One of the four files a year is written to, and how it is fetched

    Args:
        name: File stem the rows are written to.
        financial_type: CONTR or EXPEND, the hidden field the page sets.
        type_code: The search type's option value.
        list_name: Endpoint the result grid pages from, for a year-wide
            search; for a per-committee search, the committee list.
        page: Search page to open first, which starts the session.
        per_committee: True to fetch each committee's rows separately.
    """

    name: str
    financial_type: str
    type_code: str
    list_name: str
    page: str
    per_committee: bool = False


SEARCHES = (
    Search(
        "candidate_contributions",
        "CONTR",
        "CONTRIBUTOR",
        "listFinancialEntityCandResults",
        "search/searchCandidateContributions",
    ),
    Search(
        "candidate_expenditures",
        "EXPEND",
        "PAYEE",
        "listFinancialEntityCandResults",
        "search/searchCandidateExpenditures",
    ),
    Search(
        "committee_contributions",
        "CONTR",
        "COMMITTEE",
        COMMITTEE_LIST,
        "search/searchCommitteeContributions",
        per_committee=True,
    ),
    Search(
        "committee_expenditures",
        "EXPEND",
        "COMMITTEE",
        COMMITTEE_LIST,
        "search/searchCommitteeExpenditures",
        per_committee=True,
    ),
)

# every field the contribution form posts, as the page's JavaScript submits it
_CONTRIBUTION_FORM = {
    "financialSearchType": "CONTR",
    "contrSearchTypeCode": "",
    "contrCanLastName": "",
    "contrCanFirstName": "",
    "contrCommitteeName": "",
    "contributorLastName": "",
    "contributorFirstName": "",
    "contrPartyCode": "",
    "contrCandidateTypeCode": "",
    "contrOfficeCode": "",
    "contrContributorTypeCode": "",
    "contrAmountRangeCode": "",
    "electionYear": "",
    "contrSearchFromDate": "",
    "contrSearchToDate": "",
}
_EXPENDITURE_FORM = {
    "financialSearchType": "EXPEND",
    "expendSearchTypeCode": "",
    "independentExpendSearch": "false",
    "electioneeringCommSearch": "false",
    "expendCanLastName": "",
    "expendCanFirstName": "",
    "expendCommitteeName": "",
    "payeeLastName": "",
    "payeeFirstName": "",
    "expendPartyCode": "",
    "expendCandidateTypeCode": "",
    "expendOfficeCode": "",
    "expendAmountRangeCode": "",
    "electionYear": "",
    "expendSearchFromDate": "",
    "expendSearchToDate": "",
}

# CSV column -> path into the JSON record. The entity is the other party:
# the contributor on a contribution, the payee on an expenditure
FIELDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("transId", ("transId",)),
    ("reportId", ("reportId",)),
    ("transTypeCode", ("transTypeCode",)),
    ("transTypeDescr", ("transTypeDesr",)),
    ("scheduleCode", ("scheduleCode",)),
    ("lineItemCompositeCode", ("lineItemCompositeCode",)),
    ("lineItemCompositeDescr", ("lineItemCompositeDescr",)),
    ("lineItemSubTypeDescr", ("lineItemSubTypeDescr",)),
    ("amountTypeCode", ("amountTypeCode",)),
    ("amountTypeDescr", ("amountTypeDescr",)),
    ("cashAmt", ("cashAmt",)),
    ("inKindAmt", ("inKindAmt",)),
    ("totalAmt", ("totalAmt",)),
    ("datePaidStr", ("datePaidStr",)),
    ("electionYear", ("electionYear",)),
    ("candidateId", ("candidateId",)),
    ("candidateName", ("candidateName",)),
    ("politicalParty", ("politicalParty",)),
    ("officeTitle", ("officeTitle",)),
    ("committeeId", ("committeeId",)),
    ("committeeName", ("committeeName",)),
    ("committeeType", ("committeeType",)),
    ("candidateIssue", ("candidateIssue",)),
    ("entIdFrom", ("entIdFrom",)),
    ("entityTypeCode", ("entityDTO", "entityTypeCode")),
    ("entityTypeDescr", ("entityDTO", "entityTypeDescr")),
    ("entityName", ("entityDTO", "entityName")),
    ("entityLastName", ("entityDTO", "lastName")),
    ("entityFirstName", ("entityDTO", "firstName")),
    ("entityMiddleInitial", ("entityDTO", "middleInitial")),
    ("entitySalutationDescr", ("entityDTO", "salutationDescr")),
    ("entityFullName", ("entityDTO", "entityFullName")),
    ("entityCommitteeId", ("entityDTO", "committeeId")),
    ("entityCommitteeTypeDescr", ("entityDTO", "committeeTypeDescr")),
    ("entityIsCorporationInd", ("entityDTO", "isCorporationInd")),
    ("entityAddrLn1", ("entityDTO", "mailAddressDTO", "addrLn1")),
    ("entityAddrLn2", ("entityDTO", "mailAddressDTO", "addrLn2")),
    ("entityCity", ("entityDTO", "mailAddressDTO", "city")),
    ("entityState", ("entityDTO", "mailAddressDTO", "state")),
    ("entityZip5", ("entityDTO", "mailAddressDTO", "zip5")),
    ("entityZip4", ("entityDTO", "mailAddressDTO", "zip4")),
    ("entityCountryCode", ("entityDTO", "mailAddressDTO", "countryCode")),
    ("occupationDescr", ("occupationDescr",)),
    ("employerDescr", ("employerDescr",)),
    ("purposeDescr", ("purposeDescr",)),
    ("descriptionDescr", ("descriptionDescr",)),
    ("expenditurePaidCommPlatform", ("expenditurePaidCommPlatform",)),
    ("expenditurePaidCommQuantity", ("expenditurePaidCommQuantity",)),
    ("expenditurePaidCommSubMatter", ("expenditurePaidCommSubMatter",)),
    ("fundraiserName", ("fundraiserName",)),
    ("debtType", ("debtType",)),
    ("debtAmt", ("debtAmt",)),
    ("refundInd", ("refundInd",)),
    ("corpFundsInd", ("corpFundsInd",)),
    ("electioneeringInd", ("electioneeringInd",)),
    ("candidateContrInd", ("candidateContrInd",)),
    ("origTransId", ("origTransId",)),
    ("previousTransactionInd", ("previousTransactionInd",)),
)
COLUMNS = tuple(column for column, _ in FIELDS)


def build_search_form(search: Search, year: int) -> dict:
    """The fields searchFinancials expects for a year-wide search

    Returns:
        Form fields, every one the page posts, with the type and year filled
        in and the names left blank so every filer matches.
    """
    if search.financial_type == "CONTR":
        form = dict(_CONTRIBUTION_FORM)
        form["contrSearchTypeCode"] = search.type_code
    else:
        form = dict(_EXPENDITURE_FORM)
        form["expendSearchTypeCode"] = search.type_code
    form["electionYear"] = str(year)
    return form


def datatables_params(start: int, length: int, echo: int = 1) -> dict:
    """Query string for one page of a result grid

    iSortCol_0 and sSortDir_0 are required: the server answers an error page
    without them. Column 0 is the checkbox column, so the rows come in the
    server's own order.
    """
    return {
        "sEcho": echo,
        "iColumns": 9,
        "iDisplayStart": start,
        "iDisplayLength": length,
        "iSortCol_0": 0,
        "sSortDir_0": "asc",
        "iSortingCols": 1,
    }


def page_title(html: str) -> str:
    """The <title> of a CERS page, or an empty string"""
    match = _TITLE.search(html)
    return match.group(1).strip() if match else ""


def classify_search_response(html: str) -> str:
    """Say what a searchFinancials response is

    Returns:
        "results" for the results page, "empty" for the search page shown
        again with the no-records warning, and "rejected" for the search
        page shown again for any other reason (a field the server didn't
        accept) or anything else.
    """
    title = page_title(html)
    if title.endswith("(searchResults)"):
        return "results"
    if title.endswith("(search)") and _NO_RECORDS in html:
        return "empty"
    return "rejected"


def flatten_record(record: dict, overrides: dict | None = None) -> dict:
    """One CSV row from one JSON line item

    Args:
        record: The line item.
        overrides: Column values to write in place of the record's, for
            the committee columns a per-committee fetch knows from the
            committee list.
    """
    row = {}
    for column, path in FIELDS:
        value: Any = record
        for key in path:
            value = value.get(key) if isinstance(value, dict) else None
            if value is None:
                break
        row[column] = "" if value is None else value
    for column, value in (overrides or {}).items():
        row[column] = "" if value is None else value
    return row


def committee_overrides(committee: dict) -> dict:
    """The committee columns for rows fetched through the committee list"""
    return {
        "committeeId": committee.get("committeeId"),
        "committeeName": committee.get("committeeName"),
        "committeeType": committee.get("committeeTypeDescr"),
        "electionYear": committee.get("electionYear"),
    }


def transaction_year(row: dict) -> str:
    """The folder a committee row belongs in: the year of its date

    datePaidStr is MM/DD/YYYY; a row with no such date goes to UNDATED.
    """
    match = _DATE.match(str(row.get("datePaidStr") or ""))
    return match.group(1) if match else UNDATED


class CersSession:
    """One server session, holding one search

    Args:
        pause: Seconds to wait before each request.
        timeout: Seconds to wait for each response.
    """

    def __init__(
        self, pause: float = REQUEST_PAUSE, timeout: float = REQUEST_TIMEOUT
    ) -> None:
        """Open a session with the pause and timeout every request uses"""
        self.session = requests.Session()
        self.session.headers["User-Agent"] = (
            "campaign-finance-tracker (python-requests; research use)"
        )
        self.pause = pause
        self.timeout = timeout

    def _request(
        self,
        method: str,
        path: str,
        data: dict | None = None,
        params: dict | None = None,
    ) -> requests.Response:
        time.sleep(self.pause)
        response = self.session.request(
            method, BASE_URL + path, data=data, params=params, timeout=self.timeout
        )
        response.raise_for_status()
        return response

    def search(self, search: Search, year: int) -> bool:
        """Post a year-wide search into this session

        Returns:
            True if the server has rows for it, False if it has none.

        Raises:
            DownloadError: if the server rejected the search.
        """
        self._request("GET", search.page)
        form = build_search_form(search, year)
        response = self._request("POST", "searchResults/searchFinancials", data=form)
        kind = classify_search_response(response.text)
        if kind == "rejected":
            raise DownloadError(
                f"CERS rejected the {search.name} search for {year}: the page"
                f" title is {page_title(response.text)!r}"
            )
        return kind == "results"

    def page(self, list_name: str, start: int, length: int) -> dict:
        """Fetch one page of a result grid of the session's search

        Raises:
            DownloadError: if the answer is not the grid's JSON (a lost
                session answers with an HTML error page).
        """
        response = self._request(
            "GET",
            "searchResults/" + list_name,
            params=datatables_params(start, length, echo=start // max(length, 1) + 1),
        )
        try:
            data = response.json()
        except ValueError as error:
            raise DownloadError(
                f"CERS answered {list_name} with something other than JSON"
                f" ({page_title(response.text) or response.text[:80]!r})"
            ) from error
        if "aaData" not in data:
            raise DownloadError(f"CERS {list_name} answer has no aaData")
        return data

    def view_committee(self, committee_id: int) -> int:
        """Select one committee of the session's committee search

        Returns:
            How many rows the committee has in the search.
        """
        response = self._request(
            "POST",
            "searchResults/viewFinancialEntities",
            data={"candidateId": "0", "committeeId": str(committee_id)},
        )
        try:
            data = response.json()
        except ValueError as error:
            raise DownloadError(
                f"CERS answered viewFinancialEntities for committee {committee_id}"
                f" with something other than JSON"
            ) from error
        messages = data.get("validationMessages") or []
        if messages:
            raise DownloadError(
                f"CERS refused committee {committee_id}: {messages[0].get('message')}"
            )
        return int(data.get("resultCount") or 0)


class YearFiles:
    """CSV files for one search, one per year folder, written then renamed

    Each file is written to a hidden .part name and renamed when commit is
    called, so a failed run leaves the earlier files as they were.

    Args:
        output_directory: The state's raw data directory.
        name: File stem (the search name).
    """

    def __init__(self, output_directory: Path, name: str) -> None:
        """Prepare to write <output_directory>/<year>/<name>.csv files"""
        self.output_directory = Path(output_directory)
        self.name = name
        self._files: dict[str, object] = {}
        self._writers: dict[str, csv.DictWriter] = {}
        self.counts: dict[str, int] = {}

    def _partial_path(self, year: str) -> Path:
        return self.output_directory / year / f".{self.name}.csv.part"

    def final_path(self, year: str) -> Path:
        """Where a year's file ends up"""
        return self.output_directory / year / f"{self.name}.csv"

    def write(self, year: str, row: dict) -> None:
        """Write one row to the year's file, opening it on first use"""
        if year not in self._writers:
            path = self._partial_path(year)
            path.parent.mkdir(parents=True, exist_ok=True)
            file = path.open("w", newline="", encoding="utf-8")
            writer = csv.DictWriter(file, fieldnames=COLUMNS)
            writer.writeheader()
            self._files[year] = file
            self._writers[year] = writer
            self.counts[year] = 0
        self._writers[year].writerow(row)
        self.counts[year] += 1

    def commit(self) -> dict[str, Path]:
        """Close every file and move it into place

        Returns:
            Year to the file's final path.
        """
        paths = {}
        for year, file in self._files.items():
            file.close()
            self._partial_path(year).replace(self.final_path(year))
            paths[year] = self.final_path(year)
        self._files.clear()
        return paths

    def discard(self) -> None:
        """Close and delete every partial file"""
        for year, file in self._files.items():
            file.close()
            self._partial_path(year).unlink(missing_ok=True)
        self._files.clear()


def _write_pages(
    session: CersSession,
    list_name: str,
    sink: Callable[[dict], None],
    page_size: int,
    seen: set,
    overrides: dict | None = None,
) -> dict:
    """Page through one grid and pass every new row to sink

    Returns:
        {"total": rows the server reported, "written": rows passed on,
        "pages": pages fetched, "duplicate_ids": rows skipped because their
        transId was already in seen}.

    Raises:
        DownloadError: if a page could not be fetched after RETRIES tries, or
            the server stopped before all its rows were sent.
    """
    written = pages = duplicates = 0
    total = None
    start = 0
    while total is None or start < total:
        data = _with_retries(session.page, list_name, start, page_size)
        pages += 1
        reported = int(data.get("iTotalDisplayRecords", data.get("iTotalRecords", 0)))
        total = reported if total is None else total
        records = data["aaData"]
        if not records:
            break
        for record in records:
            trans_id = record.get("transId")
            if trans_id in seen:
                duplicates += 1
                continue
            seen.add(trans_id)
            sink(flatten_record(record, overrides))
            written += 1
        start += len(records)
    if total and written + duplicates < total:
        raise DownloadError(
            f"CERS sent {written + duplicates} of {total} rows from {list_name}"
        )
    return {
        "total": total or 0,
        "written": written,
        "pages": pages,
        "duplicate_ids": duplicates,
    }


def _add(result: dict, part: dict) -> None:
    for key in ("total", "written", "pages", "duplicate_ids"):
        result[key] += part[key]


def fetch_candidate_search(
    search: Search,
    year: int,
    writer: csv.DictWriter,
    page_size: int = PAGE_SIZE,
    make_session: Callable[[], CersSession] = CersSession,
) -> dict:
    """Run one year-wide candidate search and write every row it returns

    Returns:
        {"total": rows the server reported, "written": rows written,
        "pages": pages fetched, "duplicate_ids": repeated rows skipped}.

    Raises:
        DownloadError: if the search was rejected, a page could not be
            fetched after RETRIES tries, or the server stopped before all
            its rows were sent.
    """
    session = make_session()
    if not session.search(search, year):
        return {"total": 0, "written": 0, "pages": 0, "duplicate_ids": 0}
    return _write_pages(session, search.list_name, writer.writerow, page_size, set())


def fetch_committee_search(
    search: Search,
    years: list[int],
    files: YearFiles,
    page_size: int = PAGE_SIZE,
    make_session: Callable[[], CersSession] = CersSession,
) -> dict:
    """Fetch every committee the years list, once each, into year files

    For each year, the committee search is posted and the committee list
    read; each committee not fetched yet is selected and its rows (its
    whole history) are written to the folder of each row's own year.

    Returns:
        {"total", "written", "pages", "duplicate_ids"} summed over the
        committees, and "committees": how many distinct ones were fetched.
    """
    session = make_session()
    result = {"total": 0, "written": 0, "pages": 0, "duplicate_ids": 0}
    fetched: set = set()
    seen: set = set()
    for year in years:
        if not session.search(search, year):
            continue
        listing = _with_retries(session.page, search.list_name, 0, COMMITTEE_LIST_SIZE)
        listed = listing["aaData"]
        reported = int(listing.get("iTotalRecords") or len(listed))
        if len(listed) < reported:
            raise DownloadError(
                f"CERS listed {len(listed)} of {reported} committees for {year};"
                " raise COMMITTEE_LIST_SIZE"
            )
        for committee in listed:
            committee_id = committee.get("committeeId")
            if committee_id in fetched:
                continue
            fetched.add(committee_id)
            if _with_retries(session.view_committee, committee_id) == 0:
                continue
            part = _write_pages(
                session,
                COMMITTEE_ROWS,
                lambda row: files.write(transaction_year(row), row),
                page_size,
                seen,
                committee_overrides(committee),
            )
            _add(result, part)
    result["committees"] = len(fetched)
    return result


def _with_retries(fetch: Callable[..., T], *args: object) -> T:
    """Call fetch, retrying connection drops and server errors

    CERS closes connections it takes too long to answer; a retry usually
    gets the page, since the search stays in the session.
    """
    for attempt in range(1, RETRIES + 1):
        try:
            return fetch(*args)
        except (
            requests.ConnectionError,
            requests.Timeout,
            requests.HTTPError,
        ) as error:
            if attempt == RETRIES:
                raise DownloadError(f"{error} after {RETRIES} tries") from error
            print(f"Retrying after {error} (try {attempt} of {RETRIES})")
            time.sleep(RETRY_WAIT * attempt)
    raise AssertionError("unreachable")


def _describe(result: dict) -> str:
    return (
        f"{result['written']} of {result['total']} rows in {result['pages']} page(s)"
        + (f" from {result['committees']} committees" if "committees" in result else "")
        + (
            f", {result['duplicate_ids']} repeated transId(s) skipped"
            if result["duplicate_ids"]
            else ""
        )
    )


def _log(
    output_directory: Path,
    search: Search,
    years: list[int],
    result: dict,
    retrieved_at: str,
    path: Path | None,
    records: int,
) -> None:
    """Append one download record for one file (or for a search with none)"""
    record = {
        "url": BASE_URL + "searchResults/searchFinancials",
        "retrieved_at": retrieved_at,
        "finished_at": utc_now(),
        "query": {
            "search": search.name,
            "searchTypeCode": search.type_code,
            "electionYears": years,
            "list": search.list_name,
        },
        "records": records,
        "search_records": result["written"],
        "search_records_reported": result["total"],
        "pages": result["pages"],
        "duplicate_ids": result["duplicate_ids"],
    }
    if "committees" in result:
        record["committees"] = result["committees"]
    if path is not None:
        record.update(describe_file(path, relative_to=output_directory))
    else:
        record.update({"path": None, "size": 0, "sha256": None})
    append_download_record(output_directory, record)


def collect_candidate_year(
    year: int,
    search: Search,
    output_directory: Path,
    page_size: int = PAGE_SIZE,
    make_session: Callable[[], CersSession] = CersSession,
) -> Path | None:
    """Write one election year's candidate file and log it

    Returns:
        The file written, or None if the year had no rows (still logged).
    """
    files = YearFiles(output_directory, search.name)
    retrieved_at = utc_now()
    try:
        session = make_session()
        result = {"total": 0, "written": 0, "pages": 0, "duplicate_ids": 0}
        if session.search(search, year):
            result = _write_pages(
                session,
                search.list_name,
                lambda row: files.write(str(year), row),
                page_size,
                set(),
            )
    except BaseException:
        files.discard()
        raise
    paths = files.commit()
    print(f"{year} {search.name}: {_describe(result)}")
    path = paths.get(str(year))
    _log(
        output_directory, search, [year], result, retrieved_at, path, result["written"]
    )
    return path


def collect_committee_years(
    years: list[int],
    search: Search,
    output_directory: Path,
    page_size: int = PAGE_SIZE,
    make_session: Callable[[], CersSession] = CersSession,
) -> list[Path]:
    """Write the committee files for the committees the years list, and log

    Returns:
        The year files written, sorted.
    """
    files = YearFiles(output_directory, search.name)
    retrieved_at = utc_now()
    try:
        result = fetch_committee_search(search, years, files, page_size, make_session)
    except BaseException:
        files.discard()
        raise
    paths = files.commit()
    print(f"{years[0]}-{years[-1]} {search.name}: {_describe(result)}")
    if not paths:
        _log(output_directory, search, years, result, retrieved_at, None, 0)
    for year, path in sorted(paths.items()):
        _log(
            output_directory,
            search,
            years,
            result,
            retrieved_at,
            path,
            files.counts[year],
        )
    return [paths[year] for year in sorted(paths)]


@register_special_state_collector("mt")
def download_MT_data(
    start_year: int | None = None,
    end_year: int | None = None,
    output_directory: Path | None = None,
) -> None:
    """Download Montana candidate and committee transactions from CERS

    Args:
        start_year: First election year to fetch. Defaults to EARLIEST_YEAR.
        end_year: Last election year to fetch. Defaults to the current year.
        output_directory: Where the year folders go. Defaults to
            DATA_DIR/raw/mt.

    Modifies:
        Writes <election year>/candidate_*.csv for each year searched and
        <transaction year>/committee_*.csv for the committees those years
        list, and logs each file in _downloads.jsonl.

    Raises:
        DownloadError: after every year and search has been tried, if any
            could not be fetched. The error names each one.
    """
    if output_directory is None:
        output_directory = DATA_DIR / "raw" / "mt"
    else:
        output_directory = Path(output_directory).resolve()
    if start_year is None:
        start_year = EARLIEST_YEAR
    if end_year is None:
        end_year = datetime.datetime.now().year
    years = list(range(start_year, end_year + 1))
    failures = []
    for year in years:
        for search in SEARCHES:
            if search.per_committee:
                continue
            try:
                collect_candidate_year(year, search, output_directory)
            except (DownloadError, requests.RequestException) as error:
                print(f"Could not collect Montana {search.name} for {year}: {error}")
                failures.append(f"{year} {search.name}: {error}")
    for search in SEARCHES:
        if not search.per_committee:
            continue
        try:
            collect_committee_years(years, search, output_directory)
        except (DownloadError, requests.RequestException) as error:
            print(f"Could not collect Montana {search.name}: {error}")
            failures.append(f"{years[0]}-{years[-1]} {search.name}: {error}")
    if failures:
        raise DownloadError(
            f"Montana data for {len(failures)} search(es) could not be"
            " collected:\n" + "\n".join(failures)
        )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--start_year", type=int, default=None)
    parser.add_argument("--end_year", type=int, default=None)
    parser.add_argument("--output_directory", type=str, default=None)
    args = parser.parse_args()
    download_MT_data(args.start_year, args.end_year, args.output_directory)
