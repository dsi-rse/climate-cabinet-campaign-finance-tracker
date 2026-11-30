"""The Virginia collector: listing parsing, year selection, download and failures"""

from unittest import mock

import pytest
import requests
from utils.collect.downloads import DownloadError, read_download_records
from utils.collect.finance import virginia

INDEX = """
<html><head><title>apps.elections.virginia.gov - /SBE_CSV/CF/</title></head>
<body><H1>apps.elections.virginia.gov - /SBE_CSV/CF/</H1><hr>
<pre><A HREF="/SBE_CSV/">[To Parent Directory]</A><br><br>
10/18/2018 12:14 PM        &lt;dir&gt; <A HREF="/SBE_CSV/CF/2011/">2011</A><br>
 6/27/2017 12:47 PM        &lt;dir&gt; <A HREF="/SBE_CSV/CF/2012_03/">2012_03</A><br>
 6/27/2017 12:47 PM        &lt;dir&gt; <A HREF="/SBE_CSV/CF/2012_04/">2012_04</A><br>
 6/27/2017 12:47 PM        &lt;dir&gt; <A HREF="/SBE_CSV/CF/2013_01/">2013_01</A><br>
</pre><hr></body></html>
"""

EMPTY_FOLDER = """
<pre><A HREF="/SBE_CSV/">[To Parent Directory]</A><br><br></pre>
"""

FOLDER = """
<pre><A HREF="/SBE_CSV/">[To Parent Directory]</A><br><br>
11/30/2026 12:09 AM      2654517 <A HREF="/SBE_CSV/CF/2012_03/Report.csv">Report.csv</A><br>
11/30/2026 12:09 AM     20687392 <A HREF="/SBE_CSV/CF/2012_03/ScheduleA.csv">ScheduleA.csv</A><br>
</pre>
"""


def test_listing_gives_folders_and_files_without_the_parent_link():
    assert virginia.parse_listing(INDEX) == [
        "2011/",
        "2012_03/",
        "2012_04/",
        "2013_01/",
    ]
    assert virginia.parse_listing(FOLDER) == ["Report.csv", "ScheduleA.csv"]


@pytest.mark.parametrize(
    ("name", "year"),
    [
        ("2005", 2005),
        ("2005/", 2005),
        ("2024_01/", 2024),
        ("_archives/", None),
        ("Report.csv", None),
    ],
)
def test_folder_year(name, year):
    assert virginia.folder_year(name) == year


def test_select_folders_keeps_the_year_range_in_order():
    names = ["2012_04/", "2011/", "2013_01/", "2012_03/", "Report.csv"]
    assert virginia.select_folders(names, 2012, 2012) == ["2012_03", "2012_04"]
    assert virginia.select_folders(names, start_year=2013) == ["2013_01"]
    assert virginia.select_folders(names, end_year=2011) == ["2011"]
    assert virginia.select_folders(names) == ["2011", "2012_03", "2012_04", "2013_01"]


def test_user_agent_is_a_plain_product_token():
    """The server returns 403 to python-requests, curl and agents with a URL"""
    agent = virginia.HEADERS["User-Agent"]
    assert "python-requests" not in agent
    assert "curl" not in agent
    assert "http" not in agent


def _fake_get(responses: dict, fake_response):
    def fake_get(url, **kwargs):
        body = responses.get(url)
        if body is None:
            return fake_response(status_code=404, reason="Not Found", url=url)
        if isinstance(body, Exception):
            raise body
        return fake_response(content=body, url=url)

    return fake_get


def test_files_of_each_folder_in_range_are_saved_and_logged(tmp_path, fake_response):
    base = virginia.BASE_URL
    responses = {
        base: INDEX.encode(),
        base + "2012_03/": FOLDER.encode(),
        base + "2012_04/": EMPTY_FOLDER.encode(),
        base
        + "2012_03/Report.csv": b'"ReportId","CommitteeCode"\r\n"1","CC-12-00001"\r\n',
        base + "2012_03/ScheduleA.csv": b'"ReportId","Amount"\r\n"1","100.00"\r\n',
    }
    with (
        mock.patch.object(
            virginia.requests, "get", side_effect=_fake_get(responses, fake_response)
        ),
        mock.patch.object(
            virginia, "utc_now", return_value="2026-11-30T12:00:00+00:00"
        ),
    ):
        virginia.download_VA_data(
            start_year=2012, end_year=2012, output_directory=tmp_path
        )

    # 2012_04 lists no file and 2013_01 is outside the range
    assert sorted(p.name for p in tmp_path.iterdir()) == ["2012_03", "_downloads.jsonl"]
    assert sorted(p.name for p in (tmp_path / "2012_03").iterdir()) == [
        "Report.csv",
        "ScheduleA.csv",
    ]
    assert (tmp_path / "2012_03" / "ScheduleA.csv").read_bytes() == responses[
        base + "2012_03/ScheduleA.csv"
    ]
    records = read_download_records(tmp_path)
    assert [record["path"] for record in records] == [
        "2012_03/Report.csv",
        "2012_03/ScheduleA.csv",
    ]
    assert records[0]["url"] == base + "2012_03/Report.csv"


def test_a_failed_file_is_reported_after_the_others_are_collected(
    tmp_path, fake_response
):
    base = virginia.BASE_URL
    responses = {
        base: INDEX.encode(),
        base + "2012_03/": FOLDER.encode(),
        base + "2012_04/": EMPTY_FOLDER.encode(),
        base + "2012_03/Report.csv": requests.ConnectionError("connection dropped"),
        base + "2012_03/ScheduleA.csv": b'"ReportId","Amount"\r\n"1","100.00"\r\n',
    }
    with (
        mock.patch.object(
            virginia.requests, "get", side_effect=_fake_get(responses, fake_response)
        ),
        pytest.raises(
            DownloadError, match="2012_03/Report.csv: connection dropped"
        ) as error,
    ):
        virginia.download_VA_data(
            start_year=2012, end_year=2012, output_directory=tmp_path
        )
    assert (tmp_path / "2012_03" / "ScheduleA.csv").exists()
    assert "ScheduleA" not in str(error.value)


def test_an_html_body_is_not_kept_as_a_csv_file(tmp_path, fake_response):
    """An error page sent with status 200 doesn't replace an earlier download"""
    base = virginia.BASE_URL
    earlier = tmp_path / "2012_03" / "Report.csv"
    earlier.parent.mkdir(parents=True)
    earlier.write_bytes(b"earlier")
    responses = {
        base: INDEX.encode(),
        base + "2012_03/": FOLDER.encode(),
        base + "2012_04/": EMPTY_FOLDER.encode(),
        base
        + "2012_03/Report.csv": b"<HTML><HEAD><TITLE>Access Denied</TITLE></HEAD></HTML>",
        base + "2012_03/ScheduleA.csv": b'"ReportId","Amount"\r\n',
    }
    with (
        mock.patch.object(
            virginia.requests, "get", side_effect=_fake_get(responses, fake_response)
        ),
        pytest.raises(DownloadError, match="2012_03/Report.csv is an HTML page"),
    ):
        virginia.download_VA_data(
            start_year=2012, end_year=2012, output_directory=tmp_path
        )
    assert earlier.read_bytes() == b"earlier"


def test_a_rejected_listing_request_fails_at_once(tmp_path, fake_response):
    def forbidden(url, **kwargs):
        return fake_response(status_code=403, reason="Forbidden", url=url)

    with (
        mock.patch.object(virginia.requests, "get", side_effect=forbidden),
        pytest.raises(DownloadError, match="returned 403 Forbidden"),
    ):
        virginia.download_VA_data(output_directory=tmp_path)
    assert not list(tmp_path.iterdir())
