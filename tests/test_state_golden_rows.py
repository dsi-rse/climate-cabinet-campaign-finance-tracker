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
        ("va", "comet_contributions", "recipient"),
        ("va", "comet_in_kind_contributions", "recipient"),
        ("va", "comet_other_receipts", "recipient"),
        ("va", "comet_expenditures", "donor"),
        ("va", "comet_surplus_dispositions", "donor"),
        ("va", "legacy_candidate_in_kind_contributions", "recipient"),
        ("va", "legacy_candidate_other_receipts", "recipient"),
        ("va", "legacy_candidate_expenditures", "donor"),
        ("va", "legacy_candidate_surplus_dispositions", "donor"),
        ("va", "legacy_pac_contributions", "recipient"),
        ("va", "legacy_pac_in_kind_contributions", "recipient"),
        ("va", "legacy_pac_other_receipts", "recipient"),
        ("va", "legacy_pac_expenditures", "donor"),
        ("va", "legacy_pac_surplus_dispositions", "donor"),
        ("va", "legacy_pac_contributions_2004_2011", "recipient"),
        ("va", "legacy_candidate_expenditures_2001_2011", "donor"),
        ("va", "legacy_pac_expenditures_2004_2011", "donor"),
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


# ---- Virginia ----

VA_OFFICE = "candidate--member--election_result--election--office_sought"
VA_DISTRICT = "candidate--member--election_result--election--district"

VA_CANDIDATE_FILER = {
    "donor_id": "CC980001",
    "donor--full_name": "Friends of Vance Testperson",
    "donor--transactor_type": "Organization",
    "donor--transactor_type_specific": "Candidate Committee",
    "donor--candidate--member--last_name": "Testperson",
    "donor--candidate--member--first_name": "Vance",
    f"donor--{VA_OFFICE}": "State Representative",
    f"donor--{VA_DISTRICT}": "024",
    "donor--party": "Republican",
}

VA_PAC_RECIPIENT = {
    "recipient_id": "91-001",
    "recipient--full_name": "Example Insurance Agents PAC",
    "recipient--transactor_type": "Organization",
    "recipient--transactor_type_specific": None,
    "recipient--treasurer--member--last_name": "Keeper",
    "recipient--treasurer--member--first_name": "Robert",
}


def test_va_report_is_the_committee_with_its_candidate():
    table = standardize("va", "comet_report")
    # one Transactor row per report version, keyed by ReportId (see va.yaml)
    assert_row(
        only_row(table, "id", "900001"),
        {
            "full_name": "Friends of Jane Testperson",
            "transactor_type": "Organization",
            "transactor_type_specific": "Candidate Committee",
            "party": "Democrat",
            "candidate--member--full_name": "Ms. Jane Q Testperson",
            VA_OFFICE: "State Representative",
            VA_DISTRICT: "House Of Delegates - 88th District",
            "candidate--member--election_result--election--state": "va",
            "address--city": "Richmond",
            "phone_number": "804-555-0101",
            "email": "jane@example.com",
        },
    )
    assert_row(
        only_row(table, "id", "900002"),
        {
            "full_name": "Example Industry PAC",
            "transactor_type_specific": "Political Committee",
            "party": None,
            "candidate--member--full_name": None,
            VA_OFFICE: None,
        },
    )
    # a local office the schema has no value for
    assert only_row(table, "id", "900003")[VA_OFFICE] == "Other"


def test_va_contribution_is_paid_to_the_reporting_committee():
    table = standardize("va", "comet_contributions")
    assert_row(
        only_row(table, "amount", 300.0),
        {
            "recipient_id": "900001",
            "donor--first_name": "Alex",
            "donor--last_name": "Donor",
            "donor--name_prefix": "Mr.",
            "donor--transactor_type": "Individual",
            "donor--employer--organization--full_name": "Example School",
            "donor--employer--role": "Teacher",
            "donor--address--city": "Richmond",
            "date": "2023-11-03",
            "transaction_type": "contribution",
            "source_identifier": "7000001",
        },
    )
    assert_row(
        only_row(table, "amount", 20000.0),
        {
            "donor--last_name": "Example Industry PAC",
            "donor--first_name": None,
            "donor--transactor_type": "Organization",
            "date": "2023-12-22",
        },
    )
    # ".05" is five cents
    assert only_row(table, "amount", 0.05)["recipient_id"] == "900003"


def test_va_in_kind_contribution_has_its_own_date_format():
    row = only_row(standardize("va", "comet_in_kind_contributions"), "amount", 325.0)
    assert_row(
        row,
        {
            "recipient_id": "900001",
            "donor--last_name": "Donor",
            # written 2023-07-08 00:00:00
            "date": "2023-07-08",
            "transaction_type": "in_kind_contribution",
            "description": "t shirt printing",
            "source_identifier": "7100001",
        },
    )


def test_va_other_receipt_is_typed_other():
    row = only_row(standardize("va", "comet_other_receipts"), "amount", 1.25)
    assert_row(
        row,
        {
            "recipient_id": "900001",
            "donor--last_name": "Example Credit Union",
            "donor--transactor_type": "Organization",
            "date": "2023-12-31",
            "transaction_type": "other",
            "description": "Interest",
        },
    )


def test_va_expenditure_is_paid_by_the_reporting_committee():
    row = only_row(standardize("va", "comet_expenditures"), "amount", 640.0)
    assert_row(
        row,
        {
            "donor_id": "900001",
            "recipient_id": None,
            "recipient--last_name": "Example Print Shop",
            "recipient--transactor_type": "Organization",
            "recipient--address--city": "Richmond",
            "date": "2023-07-23",
            "transaction_type": "expenditure",
            "description": "Palm cards",
            "source_identifier": "7300001",
        },
    )


def test_va_loan_received_is_paid_by_the_lender():
    row = only_row(standardize("va", "comet_loans"), "amount", 5000.0)
    assert_row(
        row,
        {
            "recipient_id": "900001",
            "donor_id": None,
            "donor--last_name": "Testperson",
            "donor--transactor_type": "Individual",
            "date": "2023-08-01",
            "transaction_type": "loan",
            "reported_by": "recipient",
        },
    )


def test_va_loan_repayment_is_reversed_to_the_lender():
    table = standardize("va", "comet_loans")
    # TransactionType P: the committee pays the lender back
    assert_row(
        only_row(table, "amount", 1000.0),
        {
            "donor_id": "900001",
            "recipient_id": None,
            "recipient--last_name": "Testperson",
            "recipient--transactor_type": "Individual",
            "donor--last_name": None,
            "date": "2023-12-15",
            "transaction_type": "loan_payment",
            "reported_by": "donor",
        },
    )
    assert "transaction_direction" not in table.columns


def test_va_surplus_disposition_is_paid_out_by_the_committee():
    row = only_row(standardize("va", "comet_surplus_dispositions"), "amount", 809.5)
    assert_row(
        row,
        {
            "donor_id": "900003",
            "recipient--last_name": "Example Food Bank",
            "recipient--transactor_type": "Organization",
            "date": "2024-01-12",
            "transaction_type": "other",
            "description": "surplus funds donated",
            "reported_by": "donor",
        },
    )


def test_va_legacy_in_kind_contribution_names_the_candidate_committee():
    table = standardize("va", "legacy_candidate_in_kind_contributions")
    assert_row(
        only_row(table, "amount", 480.0),
        {
            "recipient_id": "CC980001",
            "recipient--full_name": "Friends of Vance Testperson",
            "recipient--transactor_type": "Organization",
            "recipient--transactor_type_specific": "Candidate Committee",
            "recipient--candidate--member--last_name": "Testperson",
            f"recipient--{VA_OFFICE}": "State Representative",
            f"recipient--{VA_DISTRICT}": "024",
            "recipient--party": "Republican",
            "donor--full_name": "Harris Steve",
            "donor--address--city": "Powhatan",
            "date": "1999-06-28",
            "year": "1999",
            "transaction_type": "in_kind_contribution",
            "description": "Resort passes",
        },
    )


def test_va_legacy_other_receipt():
    row = only_row(
        standardize("va", "legacy_candidate_other_receipts"), "amount", 91.36
    )
    assert_row(
        row,
        {
            "recipient_id": "CC980001",
            "donor--full_name": "Harris Steve",
            "date": "1999-11-09",
            "transaction_type": "other",
        },
    )


def test_va_legacy_loans_follow_trans_type():
    table = standardize("va", "legacy_candidate_loans")
    assert_row(
        only_row(table, "amount", 800.0),
        {
            "recipient_id": "CC980001",
            "donor--full_name": "Harris Steve",
            "transaction_type": "loan",
            "reported_by": "recipient",
        },
    )
    # Trans Type P: a repayment, reversed
    assert_row(
        only_row(table, "amount", 904.33),
        {
            "donor_id": "CC980001",
            "donor--candidate--member--last_name": "Testperson",
            "recipient_id": None,
            "recipient--full_name": "Example Resort",
            "transaction_type": "loan_payment",
            "reported_by": "donor",
        },
    )


def test_va_legacy_expenditure_is_paid_by_the_candidate_committee():
    table = standardize("va", "legacy_candidate_expenditures")
    assert_row(
        only_row(table, "amount", 200.0),
        {
            **VA_CANDIDATE_FILER,
            "recipient_id": None,
            "recipient--full_name": "Harris Steve",
            "recipient--address--city": "Powhatan",
            "date": "1999-06-03",
            "transaction_type": "expenditure",
            "description": "Postage",
        },
    )
    # a Trans Type R row in Schedule D is still spending by the committee
    assert_row(
        only_row(table, "amount", 15.0),
        {"donor_id": "CC980001", "recipient--full_name": "Postmaster General"},
    )


def test_va_legacy_surplus_disposition():
    table = standardize("va", "legacy_candidate_surplus_dispositions")
    assert_row(
        only_row(table, "amount", 31073.03),
        {
            **VA_CANDIDATE_FILER,
            "recipient--full_name": "Harris Steve",
            "date": "1999-06-23",
            "transaction_type": "other",
        },
    )


def test_va_legacy_pac_contribution_28_column_layout():
    row = only_row(standardize("va", "legacy_pac_contributions"), "amount", 250.0)
    assert_row(
        row,
        {
            **VA_PAC_RECIPIENT,
            "donor--full_name": "Harris Steve",
            "donor--employer--organization--full_name": "Example Agency",
            "donor--employer--role": "Ins.",
            "date": "1999-01-04",
            "transaction_type": "contribution",
        },
    )
    assert "recipient--candidate--member--last_name" not in row.index


def test_va_legacy_pac_in_kind_contribution():
    row = only_row(
        standardize("va", "legacy_pac_in_kind_contributions"), "amount", 480.0
    )
    assert_row(
        row,
        {
            **VA_PAC_RECIPIENT,
            "donor--full_name": "Harris Steve",
            "transaction_type": "in_kind_contribution",
        },
    )


def test_va_legacy_pac_other_receipt():
    row = only_row(standardize("va", "legacy_pac_other_receipts"), "amount", 800.0)
    assert_row(
        row,
        {
            **VA_PAC_RECIPIENT,
            "donor--full_name": "Example Resort",
            "transaction_type": "other",
        },
    )


def test_va_legacy_pac_loan_repayment_is_reversed():
    row = only_row(standardize("va", "legacy_pac_loans"), "amount", 904.33)
    assert_row(
        row,
        {
            "donor_id": "91-001",
            "donor--treasurer--member--last_name": "Keeper",
            "recipient--full_name": "Example Resort",
            "transaction_type": "loan_payment",
            "reported_by": "donor",
        },
    )


def test_va_legacy_pac_expenditure():
    row = only_row(standardize("va", "legacy_pac_expenditures"), "amount", 330.0)
    assert_row(
        row,
        {
            "donor_id": "91-001",
            "donor--full_name": "Example Insurance Agents PAC",
            "donor--transactor_type": "Organization",
            "donor--treasurer--member--last_name": "Keeper",
            "recipient--full_name": "Example Resort",
            "date": "1999-06-08",
            "transaction_type": "expenditure",
        },
    )


def test_va_legacy_pac_surplus_disposition():
    row = only_row(standardize("va", "legacy_pac_surplus_dispositions"), "amount", 10.0)
    assert_row(
        row,
        {
            "donor_id": "91-001",
            "recipient--full_name": "Postmaster General",
            "transaction_type": "other",
        },
    )


def test_va_legacy_upper_pac_contribution_dates():
    table = standardize("va", "legacy_pac_contributions_2004_2011")
    assert_row(
        only_row(table, "amount", 5000.0),
        {
            "recipient_id": "91-107",
            "recipient--full_name": "Example Society PAC",
            "recipient--transactor_type": "Organization",
            "recipient--transactor_type_specific": "Political Committee",
            "recipient--treasurer--member--last_name": "Keeper",
            "donor--full_name": "Example Holdings LLC",
            # NULL is missing
            "donor--employer--organization--full_name": None,
            "date": "2011-03-15",
            "year": "2011",
            "reported_election_year": None,
            "transaction_type": "contribution",
        },
    )
    # "7-Jan" has no year, so the date is null and only the report year is kept
    assert_row(only_row(table, "amount", 250.0), {"date": None, "year": "2011"})
    # a negative amount is kept as written
    assert only_row(table, "amount", -20.0)["donor--full_name"] == "Schulz Thomas"


def test_va_legacy_upper_candidate_expenditure():
    table = standardize("va", "legacy_candidate_expenditures_2001_2011")
    assert_row(
        only_row(table, "amount", 45.0),
        {
            "donor_id": "CC980555",
            "donor--full_name": "Reynolds for State Senate",
            "donor--transactor_type": "Organization",
            "donor--transactor_type_specific": "Candidate Committee",
            "donor--candidate--member--last_name": "Reynolds",
            f"donor--{VA_OFFICE}": "State Senator",
            f"donor--{VA_DISTRICT}": "20",
            "donor--party": "Democrat",
            "recipient--full_name": "Simply the Best Flowers",
            "recipient--employer--role": None,
            "date": "2011-01-03",
            "reported_election_year": "2011",
            "transaction_type": "expenditure",
            "description": "Gift flowers",
        },
    )
    # Trans Type R in Schedule D is still spending by the committee
    assert only_row(table, "amount", 3.14)["donor_id"] == "CC980555"


def test_va_legacy_upper_pac_expenditure():
    row = only_row(
        standardize("va", "legacy_pac_expenditures_2004_2011"), "amount", 95.09
    )
    assert_row(
        row,
        {
            "donor_id": "91-200",
            "donor--transactor_type_specific": "Political Party",
            "donor--treasurer--member--last_name": "Keeper",
            "recipient--full_name": "Click and Pledge",
            "date": "2011-01-01",
            "transaction_type": "expenditure",
        },
    )
    assert "donor--candidate--member--last_name" not in row.index
