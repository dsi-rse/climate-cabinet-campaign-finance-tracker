"""The New Jersey collector, run against an in-memory copy of ELEC's grids

The grids are server-side DataTables endpoints (see the module docstring of
utils.collect.finance.new_jersey). FakeGrids answers them from lists of rows
so the paging, the date-window split, the files written and the download log
can be checked without the network.
"""

import csv
import datetime
from pathlib import Path
from unittest import mock

import pytest
import yaml
from utils.collect.downloads import DownloadError, read_download_records
from utils.collect.finance import new_jersey
from utils.collect.finance.new_jersey import (
    CONTRIBUTIONS,
    ENTITIES,
    EXPENDITURES,
    GRIDS,
    PAGE_SIZE,
    SPLIT_THRESHOLD,
    NewJerseyAPI,
    collect_window,
    collect_year,
    collect_years,
    csv_columns,
    datatables_request,
)

CONFIG_FILE = (
    Path(__file__).parents[1]
    / "src"
    / "utils"
    / "standardize"
    / "finance"
    / "config"
    / "nj.yaml"
)


def contribution(i: int, date: str = "2024-03-07T00:00:00", **extra) -> dict:
    row = {
        "CONTRIBUTOR": f"TESTPERSON, JANE {i}",
        "Address": "1 EXAMPLE ST, TRENTON, NJ 08608",
        "EMP_NAME": None,
        "EmployerAddress": None,
        "OccupationName": None,
        "CAND_NAME": "SAMPLE, SAM S",
        "ContributorType": "INDIVIDUAL",
        "ContributionType": "MONETARY",
        "CONT_DATE": date,
        "CONT_AMT": 100.0 + i,
        "CONTRIB_S": 700000 + i,
    }
    row.update(extra)
    return row


def expenditure(i: int) -> dict:
    return {
        "PAYEE": f"EXAMPLE VENDOR {i}",
        "Address": "10 PRESS AVE, TRENTON, NJ 08608",
        "CAND_NAME": "SAMPLE, SAM S",
        "EXPENSE_DESC": "PRINTING",
        "PAYEE_TYPE": "BUSINESS/CORP",
        "CHECK_NUM": str(1000 + i),
        "CK_DATE": "2024-04-02T00:00:00",
        "CK_AMT": 50.0 + i,
        "ENTITY_S": 900001,
    }


def entity(i: int, non_pac_only: str) -> dict:
    return {
        "ENTITYNAME": f"SAMPLE, SAM {i}" if non_pac_only == "true" else f"PAC {i}",
        "LOCATION": "STATEWIDE",
        "OFFICE": "GOVERNOR" if non_pac_only == "true" else "UNION PAC",
        "PARTY": "DEMOCRAT" if non_pac_only == "true" else "LABOR ORG",
        "ELECTIONTYPE": "GENERAL",
        "ELECTIONYEAR": 2024,
        "ENTITY_S": 900000 + i,
    }


class FakeGrids(NewJerseyAPI):
    """Serves grid rows from memory and records every request

    Args:
        contributions: Rows per election year.
        expenditures: Rows per election year.
        entities: Rows per (election year, NONPACOnly value).
        honour_dates: Whether DateFrom/DateTo filter contribution rows.
        fail: (grid name, year) pairs whose requests raise.
    """

    def __init__(
        self,
        contributions: dict[int, list[dict]] | None = None,
        expenditures: dict[int, list[dict]] | None = None,
        entities: dict[tuple[int, str], list[dict]] | None = None,
        honour_dates: bool = True,
        fail: set[tuple[str, int]] = frozenset(),
    ):
        super().__init__(base_url="https://nj.example")
        self.contributions = contributions or {}
        self.expenditures = expenditures or {}
        self.entities = entities or {}
        self.honour_dates = honour_dates
        self.fail = fail
        self.requests = []

    def fetch_page(self, grid, year, start, length=PAGE_SIZE, **filters):
        self.requests.append((grid.name, year, start, length, filters))
        if (grid.name, year) in self.fail:
            raise DownloadError(f"{grid.name} {year} is down")
        if grid is ENTITIES:
            rows = self.entities.get((year, filters["NONPACOnly"]), [])
        elif grid is CONTRIBUTIONS:
            rows = self._within_dates(self.contributions.get(year, []), filters)
        else:
            rows = self._within_dates(self.expenditures.get(year, []), filters)
        return {
            "draw": 1,
            "recordsTotal": len(rows),
            "recordsFiltered": len(rows),
            "data": rows[start : start + length],
        }

    def _within_dates(self, rows, filters):
        if not self.honour_dates:
            return rows
        date_key = (
            "CONT_DATE" if "CONT_DATE" in (rows[0] if rows else {}) else "CK_DATE"
        )
        low = _parse(filters.get("DateFrom")) or datetime.date.min
        high = _parse(filters.get("DateTo")) or datetime.date.max
        return [
            row
            for row in rows
            if low <= datetime.date.fromisoformat(row[date_key][:10]) <= high
        ]


def _parse(value):
    return datetime.datetime.strptime(value, "%m/%d/%Y").date() if value else None


@pytest.fixture(autouse=True)
def no_delays():
    with mock.patch.object(new_jersey, "REQUEST_DELAY_SECONDS", 0):
        yield


def read_csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


# ---- the request ----


def test_request_declares_each_column_as_the_site_does():
    body = datatables_request(CONTRIBUTIONS, start=5000, length=5000)
    assert body["columns[1][data]"] == "Address"
    assert body["columns[1][name]"] == "STREET1"
    assert body["columns[10][data]"] == "CONTRIB_S"
    assert body["start"] == "5000"
    assert body["length"] == "5000"
    assert body["order[0][name]"] == "CONTRIBUTOR"


def test_expense_grid_posts_zero_amount_bounds():
    assert EXPENDITURES.filters["AmountFrom"] == "0"
    assert CONTRIBUTIONS.filters["AmountFrom"] == ""


# ---- paging and splitting ----


def test_a_year_is_paged_until_the_reported_total_is_reached():
    rows = [contribution(i) for i in range(2 * PAGE_SIZE + 3)]
    api = FakeGrids(contributions={2024: rows})
    written = []
    assert collect_window(api, CONTRIBUTIONS, 2024, written.extend) == len(rows)
    assert written == rows
    assert [start for _, _, start, _, _ in api.requests] == [
        0,
        PAGE_SIZE,
        2 * PAGE_SIZE,
    ]
    assert all(f["DateFrom"] == "" and f["DateTo"] == "" for *_, f in api.requests)


def test_a_short_year_takes_one_request():
    api = FakeGrids(expenditures={2024: [expenditure(i) for i in range(3)]})
    assert collect_window(api, EXPENDITURES, 2024, lambda rows: None) == 3
    assert len(api.requests) == 1


def test_a_year_over_the_threshold_is_split_by_date_with_open_outer_ends():
    """Rows dated outside the election year are still collected

    The election year is cycle attribution, so a 2024 row may be dated 2022
    or 2025; the first window has no DateFrom and the last no DateTo.
    """
    rows = (
        [contribution(i, "2022-11-01T00:00:00") for i in range(10)]
        + [contribution(i, "2024-05-01T00:00:00") for i in range(SPLIT_THRESHOLD + 1)]
        + [contribution(i, "2025-02-01T00:00:00") for i in range(10)]
    )
    api = FakeGrids(contributions={2024: rows})
    written = []
    with mock.patch.object(new_jersey, "PAGE_SIZE", SPLIT_THRESHOLD + 100):
        total = collect_window(api, CONTRIBUTIONS, 2024, written.extend)
    assert total == len(rows)
    assert sorted(r["CONT_DATE"] for r in written) == sorted(
        r["CONT_DATE"] for r in rows
    )
    windows = [(f["DateFrom"], f["DateTo"]) for *_, f in api.requests]
    assert windows[0] == ("", "")
    assert any(low == "" and high != "" for low, high in windows[1:])
    assert any(low != "" and high == "" for low, high in windows[1:])
    assert all(
        f["DateFrom"] == ""
        or f["DateTo"] == ""
        or _parse(f["DateFrom"]) <= _parse(f["DateTo"])
        for *_, f in api.requests
    )


def test_a_split_the_server_ignores_falls_back_to_paging():
    rows = [contribution(i) for i in range(SPLIT_THRESHOLD + 1)]
    api = FakeGrids(contributions={2024: rows}, honour_dates=False)
    written = []
    with mock.patch.object(new_jersey, "PAGE_SIZE", SPLIT_THRESHOLD // 2):
        assert collect_window(api, CONTRIBUTIONS, 2024, written.extend) == len(rows)
    assert len(written) == len(rows)
    # the probe, the lower half's probe that reported the same count, then
    # two more pages of the whole window; nothing is written twice
    assert [start for _, _, start, _, _ in api.requests] == [0, 0, 25000, 50000]


def test_the_entity_grid_is_never_split():
    assert not ENTITIES.splittable


# ---- files and the log ----


def test_each_grid_year_is_written_under_its_year_with_the_config_columns(tmp_path):
    api = FakeGrids(
        contributions={2024: [contribution(i) for i in range(3)]},
        expenditures={2024: [expenditure(i) for i in range(2)]},
        entities={
            (2024, "true"): [entity(1, "true")],
            (2024, "false"): [entity(2, "false")],
        },
    )
    counts = collect_years(api, [2024], tmp_path)
    assert counts == {
        ("entities", 2024): 2,
        ("contributions", 2024): 3,
        ("expenditures", 2024): 2,
    }
    with CONFIG_FILE.open() as file:
        config = yaml.safe_load(file)
    for grid, form in (
        (CONTRIBUTIONS, "contributions"),
        (EXPENDITURES, "expenditures"),
        (ENTITIES, "entities"),
    ):
        path = tmp_path / "2024" / f"{grid.name}_2024.csv"
        with path.open(newline="", encoding="utf-8") as file:
            header = next(csv.reader(file))
        assert header == csv_columns(grid) == config[form]["column_order"]
    rows = read_csv(tmp_path / "2024" / "contributions_2024.csv")
    assert rows[0]["CONTRIBUTOR"] == "TESTPERSON, JANE 0"
    assert rows[0]["ELECTION_YEAR"] == "2024"
    assert rows[0]["EMP_NAME"] == ""
    entities = read_csv(tmp_path / "2024" / "entities_2024.csv")
    assert [(e["ENTITY_LIST"], e["ENTITY_S"]) for e in entities] == [
        ("candidate", "900001"),
        ("pac", "900002"),
    ]


def test_every_file_matches_exactly_one_form(tmp_path):
    """The collector's file names are the ones nj.yaml's path patterns expect"""
    import re

    with CONFIG_FILE.open() as file:
        config = yaml.safe_load(file)
    patterns = {
        form: re.compile(details["path_pattern"])
        for form, details in config.items()
        if not details.get("meta")
    }
    for grid in GRIDS:
        name = f"2024/{grid.name}_2024.csv"
        assert [form for form, p in patterns.items() if p.search(name)] == [grid.name]


def test_each_file_is_logged(tmp_path):
    api = FakeGrids(contributions={2023: [contribution(0)]})
    collect_years(api, [2023], tmp_path)
    records = read_download_records(tmp_path)
    assert [r["path"] for r in records] == [None, "2023/contributions_2023.csv", None]
    assert [r["records"] for r in records] == [0, 1, 0]
    assert records[1]["url"].endswith(CONTRIBUTIONS.endpoint)
    assert records[1]["query"] == {"ElectionYears": 2023}
    assert records[1]["sha256"]


def test_an_empty_year_writes_no_file(tmp_path):
    api = FakeGrids()
    collect_years(api, [2002], tmp_path)
    assert not list((tmp_path / "2002").glob("*.csv"))
    assert not list(tmp_path.rglob("*.part"))


def test_a_failed_year_is_reported_after_the_others_are_collected(tmp_path):
    api = FakeGrids(
        contributions={2023: [contribution(0)], 2024: [contribution(1)]},
        fail={("contributions", 2023)},
    )
    with pytest.raises(DownloadError, match="contributions 2023"):
        collect_years(api, [2023, 2024], tmp_path)
    assert (tmp_path / "2024" / "contributions_2024.csv").exists()
    assert not (tmp_path / "2023" / "contributions_2023.csv").exists()
    assert not list(tmp_path.rglob("*.part"))
    assert all(
        r["path"] != "2023/contributions_2023.csv"
        for r in read_download_records(tmp_path)
    )


def test_a_failure_mid_year_keeps_the_previous_file(tmp_path):
    first = FakeGrids(contributions={2024: [contribution(0)]})
    collect_year(first, CONTRIBUTIONS, 2024, tmp_path)
    path = tmp_path / "2024" / "contributions_2024.csv"
    before = path.read_bytes()

    class FailsOnPageTwo(FakeGrids):
        def fetch_page(self, grid, year, start, length=PAGE_SIZE, **filters):
            if start:
                raise DownloadError("page two is down")
            return super().fetch_page(grid, year, start, length, **filters)

    second = FailsOnPageTwo(
        contributions={2024: [contribution(i) for i in range(PAGE_SIZE + 1)]}
    )
    with pytest.raises(DownloadError):
        collect_year(second, CONTRIBUTIONS, 2024, tmp_path)
    assert path.read_bytes() == before


# ---- the response ----


def test_a_page_that_is_not_a_datatables_result_is_an_error(fake_response):
    api = NewJerseyAPI(base_url="https://nj.example")
    html = fake_response(content=b"<html>challenge</html>", url="https://nj.example")
    html.headers["Content-Type"] = "text/html"
    session = mock.Mock()
    session.post.return_value = html
    api._session = session
    with pytest.raises(DownloadError, match="did not return a DataTables result"):
        api.fetch_page(CONTRIBUTIONS, 2024, 0)


def test_a_server_error_is_retried_then_raised(fake_response):
    api = NewJerseyAPI(base_url="https://nj.example")
    error = fake_response(
        status_code=500, reason="Server Error", url="https://nj.example"
    )
    session = mock.Mock()
    session.post.return_value = error
    api._session = session
    with (
        mock.patch.object(new_jersey, "RETRY_WAIT_SECONDS", 0),
        pytest.raises(DownloadError, match="returned 500"),
    ):
        api.fetch_page(EXPENDITURES, 2024, 0)
    assert session.post.call_count == new_jersey.RETRIES + 1


def test_the_request_scopes_on_the_year_and_sends_every_filter_field(fake_response):
    api = NewJerseyAPI(base_url="https://nj.example")
    page = fake_response(
        content=b'{"data": [], "recordsFiltered": 0}', url="https://nj.example"
    )
    session = mock.Mock()
    session.post.return_value = page
    api._session = session
    api.fetch_page(CONTRIBUTIONS, 2021, 0, DateFrom="01/01/2021")
    (call,) = session.post.call_args_list
    body = call.kwargs["data"]
    assert call.args[0] == "https://nj.example" + CONTRIBUTIONS.endpoint
    assert (
        call.kwargs["headers"]["Referer"]
        == "https://nj.example/SearchContributionInteractive"
    )
    assert body["ElectionYears"] == "2021"
    assert body["EntityName"] == ""
    assert body["ENTITY_S"] == ""
    assert body["DateFrom"] == "01/01/2021"
    assert set(CONTRIBUTIONS.filters) <= set(body)


# ---- the collector entry point ----


def test_download_nj_data_collects_each_year_in_the_range(tmp_path):
    fake = FakeGrids(contributions={2023: [contribution(0)], 2024: [contribution(1)]})
    with mock.patch.object(new_jersey, "NewJerseyAPI", lambda: fake):
        new_jersey.download_NJ_data(2023, 2024, output_directory=tmp_path)
    assert sorted(p.name for p in tmp_path.rglob("contributions_*.csv")) == [
        "contributions_2023.csv",
        "contributions_2024.csv",
    ]
    assert {year for _, year, *_ in fake.requests} == {2023, 2024}
