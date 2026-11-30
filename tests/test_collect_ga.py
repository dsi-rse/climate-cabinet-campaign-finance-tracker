"""The Georgia collector: request building, page parsing and what it writes"""

import json
from unittest import mock

import pytest
from utils.collect.downloads import DownloadError, read_download_records
from utils.collect.finance import georgia

RETRIEVED_AT = "2026-11-30T15:00:00+00:00"
RESULTS_PAGE = """
<form name="aspnetForm" method="post" action="Campaign_ByContributionsearchresults.aspx">
<input type="hidden" name="__EVENTTARGET" id="__EVENTTARGET" value="" />
<input type="hidden" name="__VIEWSTATE" id="__VIEWSTATE" value="dDwt&quot;abc" />
<input type="hidden" name="__EVENTVALIDATION" id="__EVENTVALIDATION" value="/wE=" />
<input type="image" name="ctl00$ContentPlaceHolder1$Export" src="../images/btnexcel.gif" />
</form>
"""
NO_RESULTS_PAGE = (
    '<form><input type="hidden" name="__VIEWSTATE" value="x" /></form>No Results.'
)
EXPENDITURE_TABLE = (
    '<table cellspacing="0" rules="all" border="1">\r\n'
    '\t<tr style="color:White;">\r\n\t\t<td>FilerID</td><td>Key</td><td>LastName</td>'
    "<td>Paid</td>\r\n\t</tr>"
    "<tr>\r\n\t\t<td>C2019000990</td><td>12</td><td>Smith &amp; Co, Inc. </td>"
    "<td>200.0000</td>\r\n\t</tr>"
    "<tr>\r\n\t\t<td>NC2009000118</td><td>&nbsp;</td><td>Park<br>Atlanta</td>"
    "<td>8.0000</td>\r\n\t</tr>\r\n</table>"
)
PEACHFILE_LISTING = {
    "data": {
        "items": [
            {"transactionTypeCode": "TCON", "year": "2018,2025,2026"},
            {"transactionTypeCode": "TEXP", "year": "2026"},
            {"transactionTypeCode": "TINVT", "year": "2026"},
        ]
    }
}
PEACHFILE_HEADER = "Filing Entity ID,Filing Entity Name,Transaction Id\r\n"


def test_peachfile_export_request_is_what_the_download_page_posts():
    assert georgia.peachfile_export_request("TEXP", 2026) == {
        "transactionTypeCode": "TEXP",
        "type": "CSV",
        "filingYear": "2026",
        "openInNewTab": False,
    }


def test_parse_peachfile_listing_reads_the_years_of_each_file_type():
    assert georgia.parse_peachfile_listing(PEACHFILE_LISTING) == {
        "TCON": {2018, 2025, 2026},
        "TEXP": {2026},
        "TINVT": {2026},
    }


def test_parse_peachfile_listing_rejects_a_response_that_is_not_the_listing():
    with pytest.raises(DownloadError, match="no data.items"):
        georgia.parse_peachfile_listing({"succeeded": False, "error": {"code": 999}})


def test_legacy_results_url_asks_for_the_whole_year_by_received_date():
    url, query = georgia.legacy_results_url("legacy_contributions", 2019)
    assert url.endswith("/Campaign_ByContributionsearchresults.aspx")
    assert (query["From"], query["To"]) == ("01/01/2019", "12/31/2019")
    assert query["ContTypeID"] == "0"
    url, query = georgia.legacy_results_url("legacy_expenditures", 2019)
    assert url.endswith("/campaign_ByExpendituresearchresults.aspx")
    assert query["ExpTypeID"] == "0"


def test_legacy_export_form_carries_the_view_state_and_presses_export():
    form = georgia.legacy_export_form(RESULTS_PAGE)
    assert form["__VIEWSTATE"] == 'dDwt"abc'
    assert form["__EVENTVALIDATION"] == "/wE="
    assert form["ctl00$ContentPlaceHolder1$Export.x"] == "1"
    assert form["ctl00$ContentPlaceHolder1$Export.y"] == "1"


def test_legacy_export_form_is_none_when_the_page_has_no_results():
    assert georgia.legacy_export_form(NO_RESULTS_PAGE) is None


def test_legacy_export_form_rejects_a_page_without_view_state():
    with pytest.raises(DownloadError, match="__VIEWSTATE"):
        georgia.legacy_export_form("<html>maintenance</html>")


def test_html_table_to_csv_writes_the_table_with_blanks_emptied(tmp_path):
    served = tmp_path / "export.xls"
    served.write_text(EXPENDITURE_TABLE, encoding="utf-8")
    csv_path = tmp_path / "2020" / "legacy_expenditures.csv"
    assert georgia.html_table_to_csv(served, csv_path) == 2
    # &nbsp; is a blank, a trailing space is dropped, a <br> is a line break
    assert csv_path.read_bytes().decode("utf-8") == (
        "FilerID,Key,LastName,Paid\r\n"
        'C2019000990,12,"Smith & Co, Inc.",200.0000\r\n'
        'NC2009000118,,"Park\nAtlanta",8.0000\r\n'
    )


def test_html_table_to_csv_rejects_ragged_rows(tmp_path):
    served = tmp_path / "export.xls"
    served.write_text("<table><tr><td>a</td><td>b</td></tr><tr><td>c</td></tr></table>")
    with pytest.raises(DownloadError, match="cells"):
        georgia.html_table_to_csv(served, tmp_path / "out.csv")
    assert not (tmp_path / "out.csv").exists()


def fake_session(fake_response, peachfile_bodies=None, legacy_fail=False):
    """A requests.Session whose get and post answer like the two systems

    Args:
        fake_response: The build_response fixture.
        peachfile_bodies: Transaction type code to the CSV body its export
            returns; a missing code returns a header-only body.
        legacy_fail: Make the legacy expenditure export return a 500.
    """
    peachfile_bodies = peachfile_bodies or {}

    def get(url, params=None, **kwargs):
        if url.endswith(".aspx"):
            return fake_response(
                content=RESULTS_PAGE.encode(), url=f"{url}?From={params['From']}"
            )
        raise AssertionError(f"unexpected GET {url}")

    def post(url, json=None, data=None, params=None, **kwargs):
        if url == georgia.PEACHFILE_LISTING_URL:
            return fake_response(
                content=__import__("json").dumps(PEACHFILE_LISTING).encode(), url=url
            )
        if url == georgia.PEACHFILE_EXPORT_URL:
            code = json["transactionTypeCode"]
            # the listing offers TCON for 2025 too, but that year has no rows
            rows = (
                "" if json["filingYear"] == "2025" else peachfile_bodies.get(code, "")
            )
            body = PEACHFILE_HEADER + rows
            return fake_response(
                content=body.encode(), headers={"Content-Type": "text/csv"}, url=url
            )
        if url == georgia.PEACHFILE_DATA_KEY_URL:
            return fake_response(
                content=b"%PDF-1.7 key", headers={"Content-Type": "application/pdf"}
            )
        if "ByContributionsearchresults" in url:
            assert data["__VIEWSTATE"] == 'dDwt"abc'
            return fake_response(
                content=b'"FilerID","Type"\r\n"C2019000990","Monetary"\r\n',
                headers={"Content-Type": "text/csv; charset=utf-8"},
                url=url,
            )
        if "ByExpendituresearchresults" in url:
            if legacy_fail:
                return fake_response(
                    status_code=500, reason="Internal Server Error", url=url
                )
            return fake_response(
                content=EXPENDITURE_TABLE.encode(),
                headers={"Content-Type": "application/vnd.ms-excel"},
                url=url,
            )
        raise AssertionError(f"unexpected POST {url}")

    session = mock.Mock()
    session.headers = {}
    session.get.side_effect = get
    session.post.side_effect = post
    return session


def test_download_writes_each_system_file_and_logs_it(tmp_path, fake_response):
    session = fake_session(
        fake_response, {"TCON": "900001,Friends of Testperson,700001\r\n"}
    )
    with (
        mock.patch.object(georgia.requests, "Session", return_value=session),
        mock.patch.object(georgia, "utc_now", return_value=RETRIEVED_AT),
    ):
        georgia.download_GA_data(2021, 2026, output_directory=tmp_path)

    root = tmp_path.resolve()
    assert (
        (root / "2021" / "legacy_contributions.csv")
        .read_bytes()
        .startswith(b'"FilerID"')
    )
    converted = (root / "2021" / "legacy_expenditures.csv").read_bytes().decode()
    assert converted.startswith("FilerID,Key,LastName,Paid\r\n")
    assert "Smith & Co, Inc." in converted
    served = list((root / "_archives").glob("legacy_expenditures_2021.*.xls"))
    assert len(served) == 1
    assert (
        (root / "2026" / "contributions.csv")
        .read_bytes()
        .endswith(b"900001,Friends of Testperson,700001\r\n")
    )
    # TEXP and TINVT returned only a header: no rows for the year, no file
    assert not (root / "2026" / "expenditures.csv").exists()
    assert not (root / "2026" / "investments.csv").exists()
    # 2022-2024 are in neither system and 2025 had only a header: no folders
    assert not any((root / str(year)).exists() for year in (2022, 2023, 2024, 2025))
    assert (
        (root / "data_keys" / "contributions_data_key.pdf")
        .read_bytes()
        .startswith(b"%PDF")
    )

    records = read_download_records(root)
    by_path = {record["path"]: record for record in records}
    assert by_path["2026/contributions.csv"]["query"] == {
        "transactionTypeCode": "TCON",
        "filingYear": 2026,
    }
    archive_record = by_path[served[0].relative_to(root).as_posix()]
    assert [f["path"] for f in archive_record["extracted"]] == [
        "2021/legacy_expenditures.csv"
    ]
    assert all(record["retrieved_at"] == RETRIEVED_AT for record in records)


def test_download_failure_names_only_the_failed_file(tmp_path, fake_response):
    session = fake_session(fake_response, legacy_fail=True)
    with (
        mock.patch.object(georgia.requests, "Session", return_value=session),
        mock.patch.object(georgia, "utc_now", return_value=RETRIEVED_AT),
        pytest.raises(DownloadError, match="2021 legacy_expenditures: .*500") as error,
    ):
        georgia.download_GA_data(2021, 2021, output_directory=tmp_path)
    assert "legacy_contributions" not in str(error.value)
    assert (tmp_path.resolve() / "2021" / "legacy_contributions.csv").exists()
    assert not (tmp_path.resolve() / "2021" / "legacy_expenditures.csv").exists()


def test_peachfile_years_come_from_the_listing(tmp_path, fake_response):
    """A year the listing does not offer is not requested"""
    session = fake_session(fake_response, {"TCON": "1,x,1\r\n"})
    with (
        mock.patch.object(georgia.requests, "Session", return_value=session),
        mock.patch.object(georgia, "utc_now", return_value=RETRIEVED_AT),
    ):
        georgia.download_GA_data(2027, 2027, output_directory=tmp_path)
    export_calls = [
        call
        for call in session.post.call_args_list
        if call.args[0] == georgia.PEACHFILE_EXPORT_URL
    ]
    assert export_calls == []
    assert json.loads(
        (tmp_path.resolve() / "_downloads.jsonl").read_text().splitlines()[0]
    )["path"].startswith("data_keys/")
