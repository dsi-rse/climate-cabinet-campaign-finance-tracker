"""Check who paid whom, how much, when and what kind, one row per case

Each test standardizes a synthetic fixture file (see
tests/data/standardize/make_az_mi_tx_fixtures.py) with the state's real config
and checks individual rows, so a mapping that swaps donor and recipient, drops
a name, or reads the wrong date column fails here rather than only showing up
in the final data.
"""

import importlib.util
from pathlib import Path

import pandas as pd
import pytest
from utils.standardize.source import DataSourceStandardizationPipeline

CONFIG_DIRECTORY = (
    Path(__file__).parents[1] / "src" / "utils" / "standardize" / "finance" / "config"
)
RAW_FIXTURE_DIRECTORY = Path(__file__).parent / "data" / "standardize" / "raw"


def standardize(
    state: str, form: str, state_data_directory: Path | None = None
) -> pd.DataFrame:
    pipeline = DataSourceStandardizationPipeline(
        state_code=state,
        form_code=form,
        config_file=CONFIG_DIRECTORY / f"{state}.yaml",
    )
    return pipeline.load_and_standardize_data_source(
        state_data_directory=state_data_directory or RAW_FIXTURE_DIRECTORY / state
    )


def load_fixture_generator(name: str):
    """Import a fixture generator script from tests/data/standardize"""
    path = Path(__file__).parent / "data" / "standardize" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def only_row(table: pd.DataFrame, column: str, value) -> pd.Series:
    """The single row where column equals value"""
    matches = table[table[column] == value]
    assert len(matches) == 1, f"{len(matches)} rows have {column} == {value!r}"
    return matches.iloc[0]


def assert_row(row: pd.Series, expected: dict) -> None:
    """Compare as stripped strings; nulls compare as None"""
    actual = {
        column: (
            None
            if column not in row.index or pd.isna(row[column])
            else str(row[column]).strip()
        )
        for column in expected
    }
    assert actual == expected


# ---- reported_by: which party filed the row ----


@pytest.mark.parametrize(
    ("state", "form", "expected"),
    [
        ("pa", "contributions", "recipient"),
        ("pa", "expense", "donor"),
        ("mi", "legacy_download_contributions_or_receipts", "recipient"),
        ("mi", "legacy_download_expenditures", "donor"),
        ("tx", "contributions", "recipient"),
        ("tx", "expenditures", "donor"),
        ("mn", "contributions", "recipient"),
        ("mn", "expenditures", "donor"),
        ("mn", "independent_expenditures", "donor"),
        ("mt", "committee_contributions", "recipient"),
        ("mt", "candidate_expenditures", "donor"),
        ("mt", "committee_expenditures", "donor"),
    ],
)
def test_reported_by_is_the_party_that_filed(state, form, expected):
    """A contribution file is the recipient's report; an expenditure file the payer's"""
    table = standardize(state, form)
    assert set(table["reported_by"]) == {expected}


def test_az_reported_by_follows_the_direction_of_each_row(
    az_advanced_search, az_access_export
):
    """Arizona files mix income and payments; reversed rows are the payer's report"""
    assert only_row(az_advanced_search, "amount", 150.0)["reported_by"] == "recipient"
    assert only_row(az_advanced_search, "amount", 250.0)["reported_by"] == "donor"
    by_type = az_access_export.groupby("transaction_type")["reported_by"].agg(set)
    assert by_type["contribution"] == {"recipient"}
    assert by_type["expense"] == {"donor"}


# ---- Arizona ----


@pytest.fixture(scope="module")
def az_advanced_search():
    return standardize("az", "advanced_search_transactions")


@pytest.fixture(scope="module")
def az_access_export():
    return standardize("az", "mdb_transactions")


def test_az_income_is_paid_to_the_committee(az_advanced_search):
    row = only_row(az_advanced_search, "amount", 150.0)
    assert_row(
        row,
        {
            "donor--first_name": "Alex",
            "donor--last_name": "Donor",
            "donor--address--city": "Phoenix",
            "recipient_id": "900001",
            "recipient--full_name": "Friends of Testperson",
            "date": "2024-03-07",
            "transaction_type": "contribution",
        },
    )


@pytest.mark.parametrize(
    ("amount", "payee", "date"),
    [
        (250.0, "Example Print Shop", "2023-01-09"),
        (1000.0, "Committee to Elect Sam Sample", "2023-01-10"),
        (12.5, "Example Diner", "2023-01-11"),
    ],
)
def test_az_expense_is_paid_by_the_committee(az_advanced_search, amount, payee, date):
    row = only_row(az_advanced_search, "amount", amount)
    assert_row(
        row,
        {
            "donor_id": "900001",
            "donor--full_name": "Friends of Testperson",
            "recipient_id": None,
            "recipient--full_name": payee,
            "date": date,
            "transaction_type": "expense",
        },
    )


def test_az_payee_details_move_with_the_payee(az_advanced_search):
    row = only_row(az_advanced_search, "amount", 250.0)
    assert_row(
        row,
        {
            "recipient--address--city": "Tucson",
            "recipient--address--state": "AZ",
            "donor--address--city": None,
        },
    )


def test_az_refund_paid_by_the_committee_is_positive(az_advanced_search):
    # written -275.0: a negative income
    row = only_row(az_advanced_search, "amount", 275.0)
    assert_row(
        row,
        {
            "donor_id": "900001",
            "recipient--first_name": "Casey",
            "recipient--last_name": "Donor",
            "date": "2024-03-10",
            "transaction_type": "refund",
        },
    )


def test_az_refund_received_by_the_committee_is_positive(az_advanced_search):
    # written -42.5: a negative expense
    row = only_row(az_advanced_search, "amount", 42.5)
    assert_row(
        row,
        {
            "donor--full_name": "Example Sign Company",
            "recipient_id": "900001",
            "date": "2024-03-11",
            "transaction_type": "refund",
        },
    )


def test_az_loan_to_a_business_is_paid_by_the_committee(az_advanced_search):
    row = only_row(az_advanced_search, "amount", 7300.0)
    assert_row(
        row,
        {
            "donor_id": "900001",
            "recipient--full_name": "Example Holdings LLC",
            "date": "2024-03-12",
            "transaction_type": "loan",
        },
    )


def test_az_advanced_search_amounts_are_non_negative(az_advanced_search):
    assert az_advanced_search["amount"].notna().all()
    assert (az_advanced_search["amount"] >= 0).all()


def test_az_direction_column_is_not_kept(az_advanced_search, az_access_export):
    assert "transaction_direction" not in az_advanced_search.columns
    assert "transaction_direction" not in az_access_export.columns


def test_az_access_export_contribution(az_access_export):
    row = only_row(az_access_export, "amount", 50.0)
    assert_row(
        row,
        {
            "donor_id": "800001",
            "recipient_id": "900001",
            "date": "2003-09-10",
            "transaction_type": "contribution",
        },
    )


@pytest.mark.parametrize(
    ("amount", "date"),
    [
        # written ($745.00): negative because it left the committee
        (745.0, "1999-12-31"),
        # "Pay a Bill" is written as a positive amount but is still a payment
        (421.37, "1996-12-02"),
    ],
)
def test_az_access_export_payment_is_paid_by_the_committee(
    az_access_export, amount, date
):
    row = only_row(az_access_export, "amount", amount)
    assert_row(
        row,
        {
            "donor_id": "900001",
            "recipient_id": "800002",
            "date": date,
            "transaction_type": "expense",
        },
    )


def test_az_access_export_amounts_are_parsed_and_non_negative(az_access_export):
    assert az_access_export["amount"].notna().all()
    assert (az_access_export["amount"] >= 0).all()


# ---- Michigan ----


@pytest.fixture(scope="module")
def mi_receipts():
    return standardize("mi", "legacy_download_contributions_or_receipts")


@pytest.fixture(scope="module")
def mi_expenditures():
    return standardize("mi", "legacy_download_expenditures")


def test_mi_independent_committee_is_an_organization(mi_receipts):
    row = only_row(mi_receipts, "amount", 50.0)
    assert_row(
        row,
        {
            "recipient_id": "9001",
            "recipient--full_name": "EXAMPLE INDUSTRY POLITICAL ACTION COMMITTEE",
            "recipient--transactor_type": "Organization",
            "recipient--transactor_type_specific": "Committee",
            "donor--first_name": "JANE",
            # l_name_or_org: a last name or an organization name
            "donor--last_name": "TESTPERSON",
            "donor--full_name": None,
            "date": "2022-03-14",
        },
    )


def test_mi_no_committee_is_labelled_an_individual(mi_receipts, mi_expenditures):
    assert set(mi_receipts["recipient--transactor_type"]) == {"Organization"}
    assert set(mi_expenditures["donor--transactor_type"]) == {"Organization"}


def test_mi_committee_contribution_to_a_candidate_committee(mi_expenditures):
    row = only_row(mi_expenditures, "amount", 25000.0)
    assert_row(
        row,
        {
            "donor_id": "9001",
            "donor--full_name": "EXAMPLE INDUSTRY POLITICAL ACTION COMMITTEE",
            "donor--transactor_type_specific": "Committee",
            "recipient_id": None,
            "recipient--last_name": "FRIENDS OF SAM SAMPLE",
            "recipient--address--city": "DETROIT",
            "recipient--candidate--member--full_name": "SAM SAMPLE",
            "recipient--candidate--member--election_result--election--office_sought": "State Representative",
            "recipient--candidate--member--election_result--election--district": "42",
            "date": "2022-10-10",
        },
    )


@pytest.mark.parametrize(
    ("amount", "first_name", "payee"),
    [(68.67, None, "EXAMPLE PRINT SHOP"), (65.0, "ALEX", "SAMPLEPERSON")],
)
def test_mi_expenditure_is_paid_by_the_filer(
    mi_expenditures, amount, first_name, payee
):
    row = only_row(mi_expenditures, "amount", amount)
    assert_row(
        row,
        {
            "donor_id": "9002",
            "donor--full_name": "FRIENDS OF SAM SAMPLE",
            "donor--transactor_type_specific": "Candidate Committee",
            "recipient--first_name": first_name,
            "recipient--last_name": payee,
        },
    )


# ---- Texas ----


def test_tx_contribution_is_dated_when_given_not_when_reported():
    table = standardize("tx", "contributions")
    row = only_row(table, "donor--last_name", "Testperson0")
    assert_row(
        row,
        {
            "recipient_id": "00090001",
            "recipient--full_name": "Example Industry PAC",
            "amount": "100.0",
            # contributionDt; the report was received 2009-02-01
            "date": "2008-12-20",
        },
    )


def test_tx_superseded_report_rows_are_dropped(tmp_path):
    """infoOnlyFlag Y marks rows a corrected report replaced; only N rows are kept

    The expenditures form inherits the filter from contributions.
    """
    generator = load_fixture_generator("make_az_mi_tx_fixtures")
    shared = {
        "formTypeCd": "MPAC",
        "filerIdent": "00090001",
        "filerTypeCd": "MPAC",
        "filerName": "Example Industry PAC",
    }
    generator.write(
        tmp_path / "contribs_01.csv",
        generator.TX_CONTRIBUTIONS,
        [
            {
                **shared,
                "infoOnlyFlag": flag,
                "reportInfoIdent": str(500 + i),
                "contributionInfoId": str(700 + i),
                "contributionDt": "20240101",
                "contributionAmount": amount,
                "contributorPersentTypeCd": "INDIVIDUAL",
                "contributorNameLast": "Testperson",
            }
            for i, (flag, amount) in enumerate(
                [("N", "100.00"), ("Y", "250.00"), ("N", "300.00")]
            )
        ],
    )
    generator.write(
        tmp_path / "expend_01.csv",
        generator.TX_EXPENDITURES,
        [
            {
                **shared,
                "infoOnlyFlag": flag,
                "reportInfoIdent": str(600 + i),
                "expendInfoId": str(800 + i),
                "expendDt": "20240101",
                "expendAmount": amount,
                "expendCatCd": "UNKNOWN",
                "payeePersentTypeCd": "ENTITY",
                "payeeNameOrganization": "Sample Vendor",
            }
            for i, (flag, amount) in enumerate([("Y", "500.00"), ("N", "600.00")])
        ],
    )

    contributions = standardize("tx", "contributions", state_data_directory=tmp_path)
    expenditures = standardize("tx", "expenditures", state_data_directory=tmp_path)

    assert sorted(contributions["amount"]) == [100.0, 300.0]
    assert expenditures["amount"].tolist() == [600.0]


def test_tx_contribution_files_numbered_past_99_are_read():
    table = standardize("tx", "contributions")
    row = only_row(table, "donor--last_name", "Laterperson0")
    assert_row(row, {"recipient_id": "00090001", "date": "2026-02-20"})


def test_tx_expenditure_is_dated_when_spent_not_when_reported():
    table = standardize("tx", "expenditures")
    row = only_row(table, "recipient--full_name", "Sample Campaign 0")
    assert_row(
        row,
        {
            "donor_id": "00090001",
            "donor--full_name": "Example Industry PAC",
            "amount": "500.0",
            # expendDt; the report was received 2002-11-01
            "date": "2002-09-20",
        },
    )


# ---- Minnesota ----

MN_EXPENSE = {
    "donor_id": "90001",
    "donor--full_name": "Testperson, Jane House Committee",
    "donor--candidate--member--last_name": "Testperson",
    "recipient--full_name": "Example Print Shop",
    "recipient--address--city": "Duluth",
    "recipient--address--state": "MN",
    "date": "2026-08-14",
}


def test_mn_expenditure_is_paid_by_the_committee():
    row = only_row(standardize("mn", "expenditures"), "amount", 250.0)
    assert_row(row, MN_EXPENSE)


def test_mn_expenditures_with_vendor_street_address_still_load(tmp_path):
    # files downloaded before 2026 have Vendor address 1 and 2
    generator = load_fixture_generator("make_mn_fixtures")
    generator.write(
        tmp_path / "expenditures_all.csv",
        generator.MN_OLD_EXPENDITURES,
        generator.EXPENDITURE_ROWS,
    )
    table = standardize("mn", "expenditures", state_data_directory=tmp_path)
    assert len(table) == len(generator.EXPENDITURE_ROWS)
    row = only_row(table, "amount", 250.0)
    assert_row(row, {**MN_EXPENSE, "recipient--address--line_1": "100 Main St"})


def test_mn_independent_expenditure_names_spender_and_target():
    table = standardize("mn", "independent_expenditures")
    row = only_row(table, "amount", 5000.0)
    assert_row(
        row,
        {
            "donor_id": "80000",
            "donor--full_name": "Example Action Fund",
            "affected_party_id": "90004",
            "affected_party--last_name": "Sample",
            "influence_type": "positive",
            "recipient--full_name": "Example Mailhouse 0",
            "recipient--address--state": "IA",
            "date": "2026-09-20",
        },
    )


# ---- Montana ----


@pytest.fixture(scope="module")
def mt_candidate_contributions():
    return standardize("mt", "candidate_contributions")


def test_mt_candidate_contribution_is_paid_to_the_candidate(
    mt_candidate_contributions,
):
    row = only_row(mt_candidate_contributions, "amount", 250.0)
    assert_row(
        row,
        {
            "source_identifier": "1000001",
            "donor_id": None,
            "donor--first_name": "Alex",
            "donor--last_name": "Donor",
            "donor--transactor_type": "Individual",
            "donor--address--city": "Helena",
            "donor--employer--role": "Teacher",
            "donor--employer--organization--full_name": "Example School District",
            "recipient_id": "90001",
            "recipient--full_name": "Testperson, Jane M",
            "recipient--party": "Democrat",
            "recipient--transactor_type": "Individual",
            "recipient--transactor_type_specific": "Candidate",
            "recipient--election_result--election--office_sought": "State Representative",
            "recipient--election_result--election--district": "99",
            "recipient--election_result--election--year": "2024",
            "date": "2024-03-07",
            "transaction_type": "contribution",
            "reported_by": "recipient",
            "reported_election_year": "2024",
        },
    )


@pytest.mark.parametrize(
    ("title", "office", "district"),
    [
        ("House District No. 08", "State Representative", "08"),
        ("Senate District No. 5", "State Senator", "5"),
        ("District Judge, District 02 Dept. 01", "Judge", "02"),
        ("Supreme Court Justice No. 3", "Supreme Court Justice", "3"),
        ("Public Service Commission District No. 4", "Misc. State", "4"),
        ("Governor", "Governor", None),
        ("County Clerk & Recorder/Superintendent of Schools", "Other", None),
    ],
)
def test_mt_office_title_splits_into_office_and_district(
    tmp_path, title, office, district
):
    generator = load_fixture_generator("make_mt_fixtures")
    rows = [{**row, "officeTitle": title} for row in generator.CANDIDATE_CONTRIBUTIONS]
    generator.write(tmp_path / "2024" / "candidate_contributions.csv", rows)
    table = standardize("mt", "candidate_contributions", state_data_directory=tmp_path)
    row = only_row(table, "amount", 250.0)
    assert_row(
        row,
        {
            "recipient--election_result--election--office_sought": office,
            "recipient--election_result--election--district": district,
        },
    )


def test_mt_pac_contributor_is_an_organization(mt_candidate_contributions):
    row = only_row(mt_candidate_contributions, "amount", 400.0)
    assert_row(
        row,
        {
            "donor--full_name": "Sample Industry PAC",
            "donor--transactor_type": "Organization",
            "donor--last_name": None,
            "description": "Printing",
            "recipient_id": "90001",
        },
    )


def test_mt_refund_is_paid_by_the_candidate(mt_candidate_contributions):
    """refundInd = Y reverses the row: the candidate pays the contributor back"""
    row = only_row(mt_candidate_contributions, "amount", 50.0)
    assert_row(
        row,
        {
            "donor_id": "90001",
            "donor--full_name": "Testperson, Jane M",
            "donor--party": "Democrat",
            "recipient_id": None,
            "recipient--last_name": "Donor",
            "recipient--first_name": "Alex",
            "transaction_type": "refund",
            "reported_by": "donor",
            "date": "2024-05-02",
        },
    )
    assert "transaction_direction" not in mt_candidate_contributions.columns


def test_mt_committee_contribution_is_paid_to_the_committee():
    row = only_row(standardize("mt", "committee_contributions"), "amount", 1001.0)
    assert_row(
        row,
        {
            "source_identifier": "1000012",
            "donor--last_name": "Donor1",
            "donor--first_name": "Alex",
            "donor--transactor_type": "Individual",
            "recipient_id": "80001",
            "recipient--full_name": "Example Action PAC",
            "recipient--transactor_type": "Organization",
            "recipient--transactor_type_specific": "Political Committee",
            "date": "2024-06-11",
            "transaction_type": "contribution",
        },
    )


@pytest.mark.parametrize(
    ("amount", "payee", "payee_type", "description", "date"),
    [
        (
            3090.0,
            "Example Print Shop",
            "Organization",
            "Campaign Radio Ads",
            "2024-10-23",
        ),
        (20.5, "Example Print Shop", "Organization", None, "2024-10-25"),
        (500.0, "Worker, Sam", "Individual", "Canvassing", "2024-10-26"),
    ],
)
def test_mt_candidate_expenditure_is_paid_by_the_candidate(
    amount, payee, payee_type, description, date
):
    row = only_row(standardize("mt", "candidate_expenditures"), "amount", amount)
    assert_row(
        row,
        {
            "donor_id": "90001",
            "donor--full_name": "Testperson, Jane M",
            "donor--transactor_type": "Individual",
            "donor--transactor_type_specific": "Candidate",
            "donor--election_result--election--office_sought": "State Representative",
            "donor--election_result--election--district": "99",
            "recipient_id": None,
            "recipient--full_name": payee,
            "recipient--transactor_type": payee_type,
            "recipient--address--city": "Helena",
            "description": description,
            "date": date,
            "transaction_type": "expenditure",
        },
    )


def test_mt_committee_independent_expenditure_is_paid_by_the_committee():
    row = only_row(standardize("mt", "committee_expenditures"), "amount", 12000.0)
    assert_row(
        row,
        {
            "source_identifier": "2000011",
            "donor_id": "80001",
            "donor--full_name": "Example Action PAC",
            "donor--transactor_type": "Organization",
            "donor--transactor_type_specific": "Political Committee",
            "recipient--full_name": "Example Print Shop",
            "recipient--address--line_1": "200 Last Chance Gulch",
            "description": "Mailers",
            "date": "2024-10-01",
            "transaction_type": "independent_expenditure",
        },
    )


def test_mt_undated_committee_rows_are_read_when_no_year_range_is_asked(tmp_path):
    generator = load_fixture_generator("make_mt_fixtures")
    generator.write(
        tmp_path / "undated" / "committee_expenditures.csv",
        generator.COMMITTEE_EXPENDITURES,
    )
    table = standardize("mt", "committee_expenditures", state_data_directory=tmp_path)
    assert len(table) == len(generator.COMMITTEE_EXPENDITURES)
