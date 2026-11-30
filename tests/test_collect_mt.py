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
    Search,
    build_search_form,
    classify_search_response,
    collect_year_search,
    committee_overrides,
    datatables_params,
    fetch_search,
    flatten_record,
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
COMMITTEES = [
    {
        "committeeId": 12725,
        "committeeName": "Quiet PAC",
        "committeeTypeDescr": "Independent",
    },
    {
        "committeeId": 12461,
        "committeeName": "Busy PAC",
        "committeeTypeDescr": "Ballot Issue",
    },
]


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


def test_committee_rows_take_the_committee_and_year_from_the_list():
    row = flatten_record(RECORD, committee_overrides(COMMITTEES[1], 2024))
    assert row["committeeId"] == 12461
    assert row["committeeName"] == "Busy PAC"
    assert row["committeeType"] == "Ballot Issue"
    assert row["electionYear"] == 2024


class FakeSession:
    """Serves records in pages from memory and remembers what was asked

    Args:
        records: Records a year-wide search returns.
        by_committee: Committee id to the records its selection returns; the
            committee list is COMMITTEES filtered to these ids.
        page_size_limit: Most records the server returns per page.
        fail_pages: Page starts that raise a connection error the first time.
        reject: True to reject the search.
    """

    def __init__(
        self,
        records=(),
        by_committee=None,
        page_size_limit=1000,
        fail_pages=(),
        reject=False,
    ):
        self.year_wide = list(records)
        self.by_committee = by_committee or {}
        self.page_size_limit = page_size_limit
        self.fail_pages = set(fail_pages)
        self.reject = reject
        self.searches = []
        self.pages = []
        self.viewed = []
        self.current = self.year_wide

    def search(self, search, year):
        self.searches.append((search.name, year))
        if self.reject:
            raise DownloadError("rejected")
        return bool(self.year_wide or self.by_committee)

    def view_committee(self, committee_id):
        self.viewed.append(committee_id)
        self.current = self.by_committee.get(committee_id, [])
        return len(self.current)

    def page(self, list_name, start, length):
        self.pages.append((list_name, start))
        if start in self.fail_pages:
            self.fail_pages.discard(start)
            raise requests.ConnectionError("Remote end closed connection")
        if list_name == COMMITTEE_LIST:
            rows = [c for c in COMMITTEES if c["committeeId"] in self.by_committee]
        else:
            rows = self.current
        page = rows[start : start + min(length, self.page_size_limit)]
        return {
            "iTotalRecords": len(rows),
            "iTotalDisplayRecords": len(rows),
            "aaData": page,
        }


def records(n, offset=0):
    return [{**RECORD, "transId": offset + i} for i in range(n)]


def make_writer():
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS)
    writer.writeheader()
    return buffer, writer


def rows_of(buffer):
    return list(csv.DictReader(io.StringIO(buffer.getvalue())))


def test_candidate_search_pages_until_every_reported_row_is_written():
    buffer, writer = make_writer()
    session = FakeSession(records(25), page_size_limit=10)
    result = fetch_search(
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
    result = fetch_search(
        CANDIDATE_CONTRIBUTIONS, 2024, writer, make_session=lambda: session
    )
    assert result["written"] == 0
    assert session.pages == []


def test_a_dropped_page_is_retried(monkeypatch):
    monkeypatch.setattr(montana, "RETRY_WAIT", 0)
    _, writer = make_writer()
    session = FakeSession(records(4), page_size_limit=2, fail_pages={2})
    result = fetch_search(
        CANDIDATE_EXPENDITURES, 2024, writer, page_size=2, make_session=lambda: session
    )
    assert result["written"] == 4
    assert [start for _, start in session.pages] == [0, 2, 2]


def test_repeated_ids_across_pages_are_counted():
    _, writer = make_writer()
    session = FakeSession(records(3) + records(1))
    result = fetch_search(
        CANDIDATE_CONTRIBUTIONS, 2024, writer, make_session=lambda: session
    )
    assert result["duplicate_ids"] == 1


def test_raises_when_the_server_stops_short():
    _, writer = make_writer()

    class ShortSession(FakeSession):
        def page(self, list_name, start, length):
            data = super().page(list_name, start, length)
            data["iTotalRecords"] = data["iTotalDisplayRecords"] = 10
            return data

    session = ShortSession(records(3))
    with pytest.raises(DownloadError, match="3 of 10"):
        fetch_search(
            CANDIDATE_CONTRIBUTIONS, 2024, writer, make_session=lambda: session
        )


def test_committee_search_selects_each_committee_and_labels_its_rows():
    buffer, writer = make_writer()
    session = FakeSession(by_committee={12725: [], 12461: records(3, offset=100)})
    result = fetch_search(
        COMMITTEE_CONTRIBUTIONS, 2024, writer, make_session=lambda: session
    )
    assert result == {
        "total": 3,
        "written": 3,
        "pages": 1,
        "duplicate_ids": 0,
        "committees": 2,
    }
    assert session.searches == [("committee_contributions", 2024)]
    assert session.viewed == [12725, 12461]
    # the empty committee's rows are never paged
    assert session.pages == [(COMMITTEE_LIST, 0), (COMMITTEE_ROWS, 0)]
    rows = rows_of(buffer)
    assert [row["transId"] for row in rows] == ["100", "101", "102"]
    assert {row["committeeName"] for row in rows} == {"Busy PAC"}
    assert {row["committeeType"] for row in rows} == {"Ballot Issue"}
    assert {row["electionYear"] for row in rows} == {"2024"}


def test_committee_search_raises_when_the_committee_list_is_cut_off(monkeypatch):
    monkeypatch.setattr(montana, "COMMITTEE_LIST_SIZE", 1)
    _, writer = make_writer()
    session = FakeSession(by_committee={12725: records(1), 12461: records(1)})
    with pytest.raises(DownloadError, match="1 of 2 committees"):
        fetch_search(COMMITTEE_EXPENDITURES, 2024, writer, make_session=lambda: session)


def test_collect_year_search_writes_the_file_and_logs_the_query(tmp_path):
    path = collect_year_search(
        2024,
        COMMITTEE_EXPENDITURES,
        tmp_path,
        make_session=lambda: FakeSession(by_committee={12461: records(2)}),
    )
    assert path == tmp_path / "2024" / "committee_expenditures.csv"
    assert [row["transId"] for row in csv.DictReader(path.open())] == ["0", "1"]
    (entry,) = read_download_records(tmp_path)
    assert entry["query"] == {
        "search": "committee_expenditures",
        "searchTypeCode": "COMMITTEE",
        "electionYear": 2024,
        "list": COMMITTEE_LIST,
    }
    assert entry["records"] == 2
    assert entry["committees"] == 1
    assert entry["path"] == "2024/committee_expenditures.csv"
    assert entry["sha256"]
    assert not list(tmp_path.glob("2024/.*"))


def test_collect_year_search_with_no_rows_writes_no_file_but_logs(tmp_path):
    path = collect_year_search(
        2011, CANDIDATE_CONTRIBUTIONS, tmp_path, make_session=FakeSession
    )
    assert path is None
    assert not (tmp_path / "2011" / "candidate_contributions.csv").exists()
    (entry,) = read_download_records(tmp_path)
    assert entry["path"] is None
    assert entry["records"] == 0


def test_collect_year_search_leaves_the_earlier_file_when_the_search_fails(tmp_path):
    earlier = tmp_path / "2024" / "candidate_contributions.csv"
    earlier.parent.mkdir()
    earlier.write_text("earlier")
    with pytest.raises(DownloadError):
        collect_year_search(
            2024,
            CANDIDATE_CONTRIBUTIONS,
            tmp_path,
            make_session=lambda: FakeSession(reject=True),
        )
    assert earlier.read_text() == "earlier"
    assert not list(tmp_path.glob("2024/.*"))
    assert read_download_records(tmp_path) == []


def test_download_raises_once_naming_every_failed_search(tmp_path, monkeypatch):
    def failing(year, search, output_directory):
        if search.per_committee:
            raise DownloadError("timed out")

    monkeypatch.setattr(montana, "collect_year_search", failing)
    with pytest.raises(DownloadError) as error:
        montana.download_MT_data(2024, 2024, tmp_path)
    assert "2024 committee_contributions" in str(error.value)
    assert "2024 committee_expenditures" in str(error.value)
    assert "candidate" not in str(error.value)


def test_search_is_a_frozen_description():
    with pytest.raises(AttributeError):
        Search("a", "CONTR", "X", "list", "page").name = "b"
