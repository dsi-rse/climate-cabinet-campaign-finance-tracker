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
  (listFinancialCommitteeResults, 488 committees for 2024), then for each
  committee a POST to viewFinancialEntities and its rows from
  listViewFinancialEntityResults. Those rows don't carry the committee's
  name, type or the election year (the page shows them from the search),
  so the collector fills those columns from the committee list and the
  year searched.

The CSV columns are the record's fields, flattened, named as CERS names
them (see FIELDS). Phone numbers and e-mail addresses in the entity record
are not kept.

Data notes, from the search pages and the JSON (2026-11):
- A search is for an election year (the cycle the filer registered for),
  not a calendar year: the 2024 candidate contributions run from 2023 into
  2025. The year folder is the election year searched. Continuing
  committees (independent, party, federal) are listed with electionYear
  2000 in the committee list, so the searched year is written instead.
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
  page. Column 0 is the checkbox, so rows come in the server's own order;
  the collector counts transIds it has already written in the same search
  and reports them, so unstable paging would show.

Each year's search is logged as one line in <raw>/mt/_downloads.jsonl (see
utils.collect.downloads) with its parameters, how many rows the server
reported and how many were written, how many pages (and committees) it took,
and the file's size and sha256.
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


def committee_overrides(committee: dict, year: int) -> dict:
    """The committee columns for rows fetched through the committee list"""
    return {
        "committeeId": committee.get("committeeId"),
        "committeeName": committee.get("committeeName"),
        "committeeType": committee.get("committeeTypeDescr"),
        "electionYear": year,
    }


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


def _write_pages(
    session: CersSession,
    list_name: str,
    writer: csv.DictWriter,
    page_size: int,
    seen: set,
    overrides: dict | None = None,
) -> dict:
    """Page through one grid and write every row

    Returns:
        {"total": rows the server reported, "written": rows written,
        "pages": pages fetched, "duplicate_ids": rows whose transId was
        already in seen}.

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
            seen.add(trans_id)
            writer.writerow(flatten_record(record, overrides))
            written += 1
        start += len(records)
    if total and written < total:
        raise DownloadError(f"CERS sent {written} of {total} rows from {list_name}")
    return {
        "total": total or 0,
        "written": written,
        "pages": pages,
        "duplicate_ids": duplicates,
    }


def fetch_search(
    search: Search,
    year: int,
    writer: csv.DictWriter,
    page_size: int = PAGE_SIZE,
    make_session: Callable[[], CersSession] = CersSession,
) -> dict:
    """Run one year's search and write every record it returns

    A candidate search is one year-wide search, paged. A committee search
    lists the year's committees, then selects each and pages its rows.

    Args:
        search: Which search type.
        year: Election year.
        writer: Where the flattened records go.
        page_size: Rows per page request.
        make_session: Factory for the session (tests pass a fake).

    Returns:
        {"total": rows the server reported, "written": rows written,
        "pages": pages fetched, "duplicate_ids": rows whose transId was
        already written in this search, "committees": committees listed
        (per-committee searches only)}.

    Raises:
        DownloadError: if the search was rejected, a page could not be
            fetched after RETRIES tries, or the server stopped before all
            its rows were sent.
    """
    session = make_session()
    result = {"total": 0, "written": 0, "pages": 0, "duplicate_ids": 0}
    if not session.search(search, year):
        return result
    seen: set = set()
    if not search.per_committee:
        return _write_pages(session, search.list_name, writer, page_size, seen)
    committees = _with_retries(session.page, search.list_name, 0, COMMITTEE_LIST_SIZE)
    listed = committees["aaData"]
    reported = int(committees.get("iTotalRecords") or len(listed))
    if len(listed) < reported:
        raise DownloadError(
            f"CERS listed {len(listed)} of {reported} committees for {year}; raise"
            " COMMITTEE_LIST_SIZE"
        )
    result["committees"] = len(listed)
    for committee in listed:
        count = _with_retries(session.view_committee, committee["committeeId"])
        if count == 0:
            continue
        part = _write_pages(
            session,
            COMMITTEE_ROWS,
            writer,
            page_size,
            seen,
            committee_overrides(committee, year),
        )
        for key in ("total", "written", "pages", "duplicate_ids"):
            result[key] += part[key]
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


def collect_year_search(
    year: int,
    search: Search,
    output_directory: Path,
    page_size: int = PAGE_SIZE,
    make_session: Callable[[], CersSession] = CersSession,
) -> Path | None:
    """Write one year's file for one search type and log the query

    The file is written to a temporary name and renamed when the search has
    been fetched, so a failed run leaves the earlier file as it was. A year
    with no rows writes no file but is still logged.

    Returns:
        The file written, or None if the year had no rows.
    """
    year_directory = output_directory / str(year)
    year_directory.mkdir(parents=True, exist_ok=True)
    final_path = year_directory / f"{search.name}.csv"
    partial_path = year_directory / f".{search.name}.csv.part"
    retrieved_at = utc_now()
    try:
        with partial_path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=COLUMNS)
            writer.writeheader()
            result = fetch_search(search, year, writer, page_size, make_session)
    except BaseException:
        partial_path.unlink(missing_ok=True)
        raise
    if result["written"] == 0:
        partial_path.unlink(missing_ok=True)
        written_path = None
    else:
        partial_path.replace(final_path)
        written_path = final_path
    print(
        f"{year} {search.name}: {result['written']} of {result['total']} rows in"
        f" {result['pages']} page(s)"
        + (f" from {result['committees']} committees" if "committees" in result else "")
        + (
            f", {result['duplicate_ids']} repeated transId(s)"
            if result["duplicate_ids"]
            else ""
        )
    )
    record = {
        "url": BASE_URL + "searchResults/searchFinancials",
        "retrieved_at": retrieved_at,
        "finished_at": utc_now(),
        "query": {
            "search": search.name,
            "searchTypeCode": search.type_code,
            "electionYear": year,
            "list": search.list_name,
        },
        "records": result["written"],
        "records_reported": result["total"],
        "pages": result["pages"],
        "duplicate_ids": result["duplicate_ids"],
    }
    if "committees" in result:
        record["committees"] = result["committees"]
    if written_path is not None:
        record.update(describe_file(written_path, relative_to=output_directory))
    else:
        record.update({"path": None, "size": 0, "sha256": None})
    append_download_record(output_directory, record)
    return written_path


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
        Writes <year>/<search>.csv for each year and search type with rows,
        and logs each search in _downloads.jsonl.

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
    failures = []
    for year in range(start_year, end_year + 1):
        for search in SEARCHES:
            try:
                collect_year_search(year, search, output_directory)
            except (DownloadError, requests.RequestException) as error:
                print(f"Could not collect Montana {search.name} for {year}: {error}")
                failures.append(f"{year} {search.name}: {error}")
    if failures:
        raise DownloadError(
            f"Montana data for {len(failures)} year-search(es) could not be"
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
