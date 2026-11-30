"""Montana collector: request building, response classification, paging"""

import csv
import io

import pytest
import requests
from utils.collect.downloads import DownloadError, read_download_records
from utils.collect.finance import montana
from utils.collect.finance.montana import (
    COLUMNS,
    COMMITTEE_LIST,
    COMMITTEE_ROWS,
    SEARCHES,
    UNDATED,
    Search,
    YearFiles,
    build_search_form,
    classify_search_response,
    collect_candidate_year,
    collect_committee_years,
    committee_overrides,
    datatables_params,
    fetch_candidate_search,
    fetch_committee_search,
    flatten_record,
    transaction_year,
)

CANDIDATE_CONTRIBUTIONS, CANDIDATE_EXPENDITURES = SEARCHES[0], SEARCHES[1]
COMMITTEE_CONTRIBUTIONS, COMMITTEE_EXPENDITURES = SEARCHES[2], SEARCHES[3]

RESULTS_PAGE = (
    "<html><title>Campaign Electronic Reporting System (searchResults)</title>"
)
EMPTY_PAGE = (
    "<html><title>Campaign Electronic Reporting System (search)</title>"
    "<span>No records match the search criteria entered.</span>"
)
REJECTED_PAGE = "<html><title>Campaign Electronic Reporting System (search)</title>"

RECORD = {
    "transId": 1694772,
    "reportId": 64526,
    "transTypeCode": "9",
    "transTypeDesr": "Individual Contributions",
    "scheduleCode": "A",
    "amountTypeCode": "PM",
    "cashAmt": 700.0,
    "inKindAmt": 0.0,
    "totalAmt": 700.0,
    "datePaidStr": "06/01/2023",
    "entIdFrom": 429,
    "entityDTO": {
        "entId": 429,
        "entityTypeCode": "ND",
        "entityTypeDescr": "Individual",
        "lastName": "Testperson",
        "firstName": "Alex",
        "entityName": None,
        "mailAddressDTO": {"addrLn1": "1 Main St", "city": "Helena", "state": "MT"},
        "phoneList": [{"phoneNum": "4065550100"}],
    },
    "occupationDescr": "Attorney",
    "employerDescr": "Example Law",
    "candidateId": 19146,
    "candidateName": "Sample, Sam",
    "electionYear": "2024",
    "refundInd": "N",
}
QUIET = {
    "committeeId": 12725,
    "committeeName": "Quiet PAC",
    "committeeTypeDescr": "Independent",
    "electionYear": "2000",
}
BUSY = {
    "committeeId": 12461,
    "committeeName": "Busy PAC",
    "committeeTypeDescr": "Ballot Issue",
    "electionYear": "2024",
}


def test_every_search_type_posts_the_forms_fields_with_only_type_and_year():
    for search in SEARCHES:
        form = build_search_form(search, 2024)
        filled = {k: v for k, v in form.items() if v not in ("", "false")}
        if search.financial_type == "CONTR":
            assert filled == {
                "financialSearchType": "CONTR",
                "contrSearchTypeCode": search.type_code,
                "electionYear": "2024",
            }
        else:
            assert filled == {
                "financialSearchType": "EXPEND",
                "expendSearchTypeCode": search.type_code,
                "electionYear": "2024",
            }


def test_candidate_searches_are_year_wide_and_committee_searches_per_committee():
    assert [s.per_committee for s in SEARCHES] == [False, False, True, True]
    assert {s.type_code for s in SEARCHES if s.per_committee} == {"COMMITTEE"}
    assert {s.list_name for s in SEARCHES if s.per_committee} == {COMMITTEE_LIST}


def test_datatables_params_carry_the_required_sort_fields():
    params = datatables_params(2000, 1000)
    assert params["iDisplayStart"] == 2000
    assert params["iDisplayLength"] == 1000
    assert "iSortCol_0" in params
    assert "sSortDir_0" in params


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        (RESULTS_PAGE, "results"),
        (EMPTY_PAGE, "empty"),
        (REJECTED_PAGE, "rejected"),
        (
            "<html><title>Campaign Electronic Reporting System (resourceNotFound)</title>",
            "rejected",
        ),
        ("", "rejected"),
    ],
)
def test_search_response_is_classified_by_title(html, expected):
    assert classify_search_response(html) == expected


def test_flatten_record_keeps_the_columns_and_drops_phone_numbers():
    row = flatten_record(RECORD)
    assert list(row) == list(COLUMNS)
    assert row["transId"] == 1694772
    assert row["entityLastName"] == "Testperson"
    assert row["entityCity"] == "Helena"
    assert row["entityName"] == ""
    assert row["committeeId"] == ""
    assert "4065550100" not in "".join(str(value) for value in row.values())


def test_flatten_record_survives_a_missing_entity():
    row = flatten_record({"transId": 1, "entityDTO": None})
    assert row["entityLastName"] == ""


def test_committee_rows_take_the_committee_columns_from_the_list():
    row = flatten_record(RECORD, committee_overrides(BUSY))
    assert row["committeeId"] == 12461
    assert row["committeeName"] == "Busy PAC"
    assert row["committeeType"] == "Ballot Issue"
    assert row["electionYear"] == "2024"


@pytest.mark.parametrize(
    ("date", "year"),
    [
        ("06/01/2023", "2023"),
        ("12/31/2010", "2010"),
        ("", UNDATED),
        ("2023-06-01", UNDATED),
    ],
)
def test_committee_rows_are_filed_under_the_year_of_their_date(date, year):
    assert transaction_year({"datePaidStr": date}) == year


class FakeSession:
    """Serves records in pages from memory and remembers what was asked

    Args:
        records: Records a year-wide candidate search returns.
        committees_by_year: Year to the committee records its search lists.
        rows_by_committee: Committee id to the records its selection returns.
        page_size_limit: Most records the server returns per page.
        fail_pages: Page starts that raise a connection error the first time.
        reject: True to reject every search.
    """

    def __init__(
        self,
        records=(),
        committees_by_year=None,
        rows_by_committee=None,
        page_size_limit=1000,
        fail_pages=(),
        reject=False,
    ):
        self.year_wide = list(records)
        self.committees_by_year = committees_by_year or {}
        self.rows_by_committee = rows_by_committee or {}
        self.page_size_limit = page_size_limit
        self.fail_pages = set(fail_pages)
        self.reject = reject
        self.searches = []
        self.pages = []
        self.viewed = []
        self.year = None
        self.current = self.year_wide

    def search(self, search, year):
        self.searches.append((search.name, year))
        if self.reject:
            raise DownloadError("rejected")
        self.year = year
        if search.per_committee:
            return bool(self.committees_by_year.get(year))
        return bool(self.year_wide)

    def view_committee(self, committee_id):
        self.viewed.append(committee_id)
        self.current = self.rows_by_committee.get(committee_id, [])
        return len(self.current)

    def page(self, list_name, start, length):
        self.pages.append((list_name, start))
        if start in self.fail_pages:
            self.fail_pages.discard(start)
            raise requests.ConnectionError("Remote end closed connection")
        if list_name == COMMITTEE_LIST:
            rows = self.committees_by_year.get(self.year, [])
        else:
            rows = self.current
        page = rows[start : start + min(length, self.page_size_limit)]
        return {
            "iTotalRecords": len(rows),
            "iTotalDisplayRecords": len(rows),
            "aaData": page,
        }


def records(n, offset=0, date="06/01/2023"):
    return [{**RECORD, "transId": offset + i, "datePaidStr": date} for i in range(n)]


def make_writer():
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS)
    writer.writeheader()
    return buffer, writer


def rows_of(buffer):
    return list(csv.DictReader(io.StringIO(buffer.getvalue())))


def read_rows(path):
    with path.open() as file:
        return list(csv.DictReader(file))


def test_candidate_search_pages_until_every_reported_row_is_written():
    buffer, writer = make_writer()
    session = FakeSession(records(25), page_size_limit=10)
    result = fetch_candidate_search(
        CANDIDATE_CONTRIBUTIONS,
        2024,
        writer,
        page_size=10,
        make_session=lambda: session,
    )
    assert result == {"total": 25, "written": 25, "pages": 3, "duplicate_ids": 0}
    assert session.pages == [
        (CANDIDATE_CONTRIBUTIONS.list_name, s) for s in (0, 10, 20)
    ]
    assert [row["transId"] for row in rows_of(buffer)] == [str(i) for i in range(25)]


def test_search_with_no_rows_fetches_no_pages():
    _, writer = make_writer()
    session = FakeSession()
    result = fetch_candidate_search(
        CANDIDATE_CONTRIBUTIONS, 2024, writer, make_session=lambda: session
    )
    assert result["written"] == 0
    assert session.pages == []


def test_a_dropped_page_is_retried(monkeypatch):
    monkeypatch.setattr(montana, "RETRY_WAIT", 0)
    _, writer = make_writer()
    session = FakeSession(records(4), page_size_limit=2, fail_pages={2})
    result = fetch_candidate_search(
        CANDIDATE_EXPENDITURES, 2024, writer, page_size=2, make_session=lambda: session
    )
    assert result["written"] == 4
    assert [start for _, start in session.pages] == [0, 2, 2]


def test_a_row_served_twice_is_written_once_and_counted():
    """CERS's page order isn't quite stable: a row can straddle two pages"""
    buffer, writer = make_writer()
    session = FakeSession(records(3) + records(1))
    result = fetch_candidate_search(
        CANDIDATE_CONTRIBUTIONS, 2024, writer, make_session=lambda: session
    )
    assert result == {"total": 4, "written": 3, "pages": 1, "duplicate_ids": 1}
    assert [row["transId"] for row in rows_of(buffer)] == ["0", "1", "2"]


def test_raises_when_the_server_stops_short():
    _, writer = make_writer()

    class ShortSession(FakeSession):
        def page(self, list_name, start, length):
            data = super().page(list_name, start, length)
            data["iTotalRecords"] = data["iTotalDisplayRecords"] = 10
            return data

    session = ShortSession(records(3))
    with pytest.raises(DownloadError, match="3 of 10"):
        fetch_candidate_search(
            CANDIDATE_CONTRIBUTIONS, 2024, writer, make_session=lambda: session
        )


def test_committee_search_fetches_each_committee_once_and_files_rows_by_date(tmp_path):
    files = YearFiles(tmp_path, "committee_contributions")
    session = FakeSession(
        committees_by_year={2013: [QUIET, BUSY], 2014: [BUSY]},
        rows_by_committee={
            12725: [],
            12461: records(2, date="06/01/2013")
            + records(1, offset=10, date="06/01/2020")
            + records(1, offset=20, date=""),
        },
    )
    result = fetch_committee_search(
        COMMITTEE_CONTRIBUTIONS, [2013, 2014], files, make_session=lambda: session
    )
    paths = files.commit()
    assert result == {
        "total": 4,
        "written": 4,
        "pages": 1,
        "duplicate_ids": 0,
        "committees": 2,
    }
    assert session.searches == [
        ("committee_contributions", 2013),
        ("committee_contributions", 2014),
    ]
    # Busy PAC is listed in both years but fetched once; Quiet PAC has no rows
    assert session.viewed == [12725, 12461]
    assert session.pages == [
        (COMMITTEE_LIST, 0),
        (COMMITTEE_ROWS, 0),
        (COMMITTEE_LIST, 0),
    ]
    assert sorted(paths) == ["2013", "2020", UNDATED]
    rows_2013 = read_rows(paths["2013"])
    assert [row["transId"] for row in rows_2013] == ["0", "1"]
    assert {row["committeeName"] for row in rows_2013} == {"Busy PAC"}
    assert {row["electionYear"] for row in rows_2013} == {"2024"}
    assert [row["transId"] for row in read_rows(paths["2020"])] == ["10"]
    assert [row["transId"] for row in read_rows(paths[UNDATED])] == ["20"]


def test_committee_search_raises_when_the_committee_list_is_cut_off(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(montana, "COMMITTEE_LIST_SIZE", 1)
    files = YearFiles(tmp_path, "committee_expenditures")
    session = FakeSession(
        committees_by_year={2024: [QUIET, BUSY]},
        rows_by_committee={12725: records(1), 12461: records(1)},
    )
    with pytest.raises(DownloadError, match="1 of 2 committees"):
        fetch_committee_search(
            COMMITTEE_EXPENDITURES, [2024], files, make_session=lambda: session
        )


def test_collect_candidate_year_writes_the_file_and_logs_the_query(tmp_path):
    path = collect_candidate_year(
        2024,
        CANDIDATE_EXPENDITURES,
        tmp_path,
        make_session=lambda: FakeSession(records(2, date="10/01/2024")),
    )
    assert path == tmp_path / "2024" / "candidate_expenditures.csv"
    assert [row["transId"] for row in read_rows(path)] == ["0", "1"]
    (entry,) = read_download_records(tmp_path)
    assert entry["query"] == {
        "search": "candidate_expenditures",
        "searchTypeCode": "PAYEE",
        "electionYears": [2024],
        "list": CANDIDATE_EXPENDITURES.list_name,
    }
    assert entry["records"] == 2
    assert entry["path"] == "2024/candidate_expenditures.csv"
    assert entry["sha256"]
    assert not list(tmp_path.glob("2024/.*"))


def test_collect_candidate_year_files_rows_under_the_election_year_not_their_date(
    tmp_path,
):
    """A 2024 candidate's 2023 contributions belong to the 2024 cycle"""
    path = collect_candidate_year(
        2024,
        CANDIDATE_CONTRIBUTIONS,
        tmp_path,
        make_session=lambda: FakeSession(records(2, date="06/01/2023")),
    )
    assert path == tmp_path / "2024" / "candidate_contributions.csv"
    assert not (tmp_path / "2023").exists()


def test_collect_candidate_year_with_no_rows_writes_no_file_but_logs(tmp_path):
    path = collect_candidate_year(
        2011, CANDIDATE_CONTRIBUTIONS, tmp_path, make_session=FakeSession
    )
    assert path is None
    assert not (tmp_path / "2011").exists() or not list((tmp_path / "2011").iterdir())
    (entry,) = read_download_records(tmp_path)
    assert entry["path"] is None
    assert entry["records"] == 0


def test_collect_candidate_year_leaves_the_earlier_file_when_the_search_fails(tmp_path):
    earlier = tmp_path / "2024" / "candidate_contributions.csv"
    earlier.parent.mkdir()
    earlier.write_text("earlier")
    with pytest.raises(DownloadError):
        collect_candidate_year(
            2024,
            CANDIDATE_CONTRIBUTIONS,
            tmp_path,
            make_session=lambda: FakeSession(reject=True),
        )
    assert earlier.read_text() == "earlier"
    assert not list(tmp_path.glob("2024/.*"))
    assert read_download_records(tmp_path) == []


def test_collect_committee_years_logs_one_record_per_year_file(tmp_path):
    session = FakeSession(
        committees_by_year={2013: [BUSY]},
        rows_by_committee={
            12461: records(2, date="01/01/2013")
            + records(3, offset=5, date="01/01/2014")
        },
    )
    paths = collect_committee_years(
        [2013], COMMITTEE_CONTRIBUTIONS, tmp_path, make_session=lambda: session
    )
    assert paths == [
        tmp_path / "2013" / "committee_contributions.csv",
        tmp_path / "2014" / "committee_contributions.csv",
    ]
    log = read_download_records(tmp_path)
    assert [(entry["path"], entry["records"]) for entry in log] == [
        ("2013/committee_contributions.csv", 2),
        ("2014/committee_contributions.csv", 3),
    ]
    assert {entry["search_records"] for entry in log} == {5}
    assert {entry["committees"] for entry in log} == {1}
    assert log[0]["query"]["electionYears"] == [2013]


def test_collect_committee_years_discards_partial_files_when_a_page_fails(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(montana, "RETRY_WAIT", 0)
    monkeypatch.setattr(montana, "RETRIES", 1)
    session = FakeSession(
        committees_by_year={2013: [BUSY]},
        rows_by_committee={12461: records(4)},
        page_size_limit=2,
        fail_pages={2},
    )
    with pytest.raises(DownloadError):
        collect_committee_years(
            [2013],
            COMMITTEE_CONTRIBUTIONS,
            tmp_path,
            page_size=2,
            make_session=lambda: session,
        )
    assert not list(tmp_path.rglob("*.csv"))
    assert not list(tmp_path.rglob(".*part"))


def test_download_runs_candidates_per_year_and_committees_over_the_range(
    tmp_path, monkeypatch
):
    calls = []
    monkeypatch.setattr(
        montana,
        "collect_candidate_year",
        lambda year, search, directory: calls.append((year, search.name)),
    )
    monkeypatch.setattr(
        montana,
        "collect_committee_years",
        lambda years, search, directory: calls.append((tuple(years), search.name)),
    )
    montana.download_MT_data(2013, 2014, tmp_path)
    assert calls == [
        (2013, "candidate_contributions"),
        (2013, "candidate_expenditures"),
        (2014, "candidate_contributions"),
        (2014, "candidate_expenditures"),
        ((2013, 2014), "committee_contributions"),
        ((2013, 2014), "committee_expenditures"),
    ]


def test_download_raises_once_naming_every_failed_search(tmp_path, monkeypatch):
    def failing_year(year, search, output_directory):
        if year == 2013:
            raise DownloadError("timed out")

    def failing_range(years, search, output_directory):
        raise DownloadError("dropped")

    monkeypatch.setattr(montana, "collect_candidate_year", failing_year)
    monkeypatch.setattr(montana, "collect_committee_years", failing_range)
    with pytest.raises(DownloadError) as error:
        montana.download_MT_data(2013, 2014, tmp_path)
    message = str(error.value)
    assert "4 search(es)" in message
    assert "2013 candidate_contributions" in message
    assert "2014 candidate" not in message
    assert "2013-2014 committee_expenditures" in message


def test_search_is_a_frozen_description():
    with pytest.raises(AttributeError):
        Search("a", "CONTR", "X", "list", "page").name = "b"
