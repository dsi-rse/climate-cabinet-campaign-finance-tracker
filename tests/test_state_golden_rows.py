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
        ("wi", "receipts", "recipient"),
        ("wi", "disbursements", "donor"),
        ("wi", "conduit_contributions", "donor"),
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


# ---- Wisconsin ----


@pytest.fixture(scope="module")
def wi_receipts():
    return standardize("wi", "receipts")


@pytest.fixture(scope="module")
def wi_disbursements():
    return standardize("wi", "disbursements")


@pytest.fixture(scope="module")
def wi_committees():
    return standardize("wi", "committees")


def test_wi_contribution_is_paid_by_the_contributor_to_the_filer(wi_receipts):
    row = only_row(wi_receipts, "amount", 50.0)
    assert_row(
        row,
        {
            "source_identifier": "12000001",
            "donor_id": "700001",
            "donor--full_name": "Jane Q Testperson",
            "donor--transactor_type": "Individual",
            "donor--transactor_type_specific": "Individual",
            "donor--address--city": "Madison",
            "donor--employer--role": "Teacher",
            # the filer is the Payee; its entity id, not its Registrant ID
            "recipient_id": "900001",
            "recipient--full_name": "Friends of Sam Sample",
            "recipient--transactor_type": "Organization",
            "recipient--transactor_type_specific": "Candidate Committee",
            "recipient--party": "Democrat",
            "date": "2024-10-03",
            "transaction_type": "contribution",
            "reported_election_year": "2024",
            # the Related Entity of a conduit contribution is the conduit it
            # came through, not an affected party
            "affected_party_id": None,
            "affected_party--full_name": None,
        },
    )


def test_wi_in_kind_contribution_from_a_committee(wi_receipts):
    row = only_row(wi_receipts, "amount", 300.0)
    assert_row(
        row,
        {
            "donor_id": "900002",
            "donor--full_name": "Example Industry PAC",
            "donor--transactor_type": "Organization",
            "donor--transactor_type_specific": "Committee",
            "recipient_id": "900001",
            "date": "2024-10-10",
            "transaction_type": "in_kind_contribution",
            "description": "Yard signs",
        },
    )


def test_wi_anonymous_contributor_has_no_id_or_type(wi_receipts):
    # entity id 1 is the site's placeholder for an anonymous contributor
    row = only_row(wi_receipts, "amount", 20.5)
    assert_row(
        row,
        {
            "donor_id": None,
            "donor--full_name": "Anonymous",
            "donor--transactor_type": None,
            "donor--transactor_type_specific": None,
            "recipient_id": "900002",
            "recipient--transactor_type_specific": "Political Committee",
            "recipient--party": None,
            "reported_election_year": None,
        },
    )


def test_wi_disbursement_is_paid_by_the_filer(wi_disbursements):
    row = only_row(wi_disbursements, "amount", 1250.75)
    assert_row(
        row,
        {
            "source_identifier": "12000004",
            "donor_id": "900001",
            "donor--full_name": "Friends of Sam Sample",
            "donor--transactor_type": "Organization",
            "donor--transactor_type_specific": "Candidate Committee",
            "donor--party": "Democrat",
            "recipient_id": "800001",
            "recipient--full_name": "Example Print Shop",
            "recipient--transactor_type": "Organization",
            "recipient--transactor_type_specific": "Company",
            "recipient--address--city": "Green Bay",
            "date": "2024-10-04",
            "transaction_type": "expense",
            "description": "Mailers",
            "reported_election_year": "2024",
        },
    )


def test_wi_independent_expenditure_names_the_affected_candidate(wi_disbursements):
    row = only_row(wi_disbursements, "amount", 5000.0)
    assert_row(
        row,
        {
            "donor_id": "1190003",
            "donor--full_name": "Badger Action Fund",
            "donor--transactor_type_specific": "Independent Expenditure Committee",
            "recipient--full_name": "Example Media LLC",
            "recipient--address--state": "IL",
            "affected_party_id": "900001",
            "affected_party--full_name": "Friends of Sam Sample",
            "affected_party--transactor_type": "Organization",
            "influence_type": "negative",
            "transaction_type": "independent_expenditure",
            "date": "2024-10-20",
        },
    )


def test_wi_returned_contribution_is_a_refund_to_the_donor(wi_disbursements):
    row = only_row(wi_disbursements, "amount", 100.0)
    assert_row(
        row,
        {
            "donor_id": "900001",
            "recipient_id": "700002",
            "recipient--full_name": "Alex Donor",
            "recipient--transactor_type": "Individual",
            "transaction_type": "refund",
            "affected_party_id": None,
        },
    )


def test_wi_conduit_contribution_is_the_conduits_report():
    table = standardize("wi", "conduit_contributions")
    row = only_row(table, "amount", 250.0)
    assert_row(
        row,
        {
            "source_identifier": "12000007",
            "donor_id": "900004",
            "donor--full_name": "Example Conduit Direct Givers",
            "donor--transactor_type": "Organization",
            "donor--transactor_type_specific": "Committee",
            "recipient_id": "700010",
            "recipient--full_name": "Chris Member0",
            "recipient--transactor_type": "Individual",
            "date": "2024-10-10",
            "transaction_type": "contribution",
            "description": "2024 General",
        },
    )
    assert only_row(table, "amount", 40.0)["transaction_type"] == "other"


def test_wi_direction_columns_are_fixed(wi_receipts, wi_disbursements):
    assert "transaction_direction" not in wi_receipts.columns
    assert "transaction_direction" not in wi_disbursements.columns


def test_wi_candidate_committee_registration_has_its_candidate_and_race(
    wi_committees,
):
    row = only_row(wi_committees, "full_name", "Friends of Sam Sample")
    assert_row(
        row,
        {
            "transactor_type": "Organization",
            "transactor_type_specific": "Candidate Committee",
            "party": "Democrat",
            "email": "sam@example.com",
            "phone_number": "6085550100",
            "address--full_address": "100 Main St\nMadison, WI 53703, United States",
            "candidate--member--full_name": "Sam Sample",
            "candidate--member--election_result--election--office_sought": "State Representative",
            "candidate--member--election_result--election--district": "65",
            "candidate--member--election_result--election--year": "2026",
        },
    )
    # Registrant ID is not mapped to id: it would collide with the entity ids
    assert "id" not in wi_committees.columns


def test_wi_pac_registration_has_no_candidate(wi_committees):
    row = only_row(wi_committees, "full_name", "Example Industry PAC")
    assert_row(
        row,
        {
            "transactor_type_specific": "Political Committee",
            "party": None,  # written '-
            "candidate--member--full_name": None,  # written N/A
            "candidate--member--election_result--election--office_sought": None,
        },
    )
    conduit = only_row(wi_committees, "full_name", "Example Conduit Direct Givers")
    assert conduit["transactor_type_specific"] == "Committee"
