"""Generate synthetic Georgia raw files that mirror the PeachFile download layouts.

All names, ids, addresses and amounts are fake. Headers and value formats are
copied from the commission's Data Download CSVs (2026-11-30 download, see
utils.collect.finance.georgia): one file per filing year for contributions,
expenditures and investments, dates as MM/DD/YYYY, amounts as $1,234.56 with
returned money in parentheses, zip codes as Excel formulas (="30314", ="" when
blank), and the expenditure file's "Filing Entity Name " header with a
trailing space. The files are written in latin-1, as the real ones are read.

Each file has three rows, the number tests/test_state_configs.py expects. The
rows are chosen so tests/test_state_golden_rows.py can check who paid whom,
including a reversed row (a returned contribution, a returned expenditure).

Run from the repository root:
    uv run python tests/data/standardize/make_ga_fixtures.py
"""

import csv
from pathlib import Path

RAW_DIRECTORY = Path(__file__).parent / "raw"

CONTRIBUTIONS = "Filing Entity ID,Filing Entity Name,Campaign Committee Name,Registration Type,Registration Subtype,Transaction Id,Transaction Type,Transaction Sub Type,Financial Institution Name,Contributor Type,Contributor Last Name,Contributor First Name,Contributor Middle Name,Contributor Country,Contributor Address Line 1,Contributor Address Line 2,Contributor Address City,Contributor Address State,Contributor Address Zip Code,Fiduciary Relationship,Fiduciary Relationship Details,Person Responsible for Loan Repayment Last Name,Person Responsible for Loan Repayment First Name,Person Responsible for Loan Repayment Middle Name,Person Responsible for Loan Repayment Address line 1,Person Responsible for Loan Repayment Address line 2,Person Responsible for Loan Repayment City,Person Responsible for Loan Repayment State,Person Responsible for Loan Repayment Zip Code,Contributor/Person Responsible for Loan Occupation,Contributor/Person Responsible for Loan Employer,Regulated Entity,Regulated Entity Name,Transaction Date,Transaction Amount,Election Type,Election Year,Transaction Description,Amended,Timed Report Name,Timed Report Filed Date,Disclosure Report Name,Report Filed Date"
EXPENDITURES = "Filing Entity Id,Filing Entity Name ,Campaign Committee Name,Registration Type,Registration Sub-Type,Transaction ID,Transaction Type,Transaction Sub Type,Purpose,Number of Unitemized Transactions,Payee Type,Payee Last Name,Payee First Name,Payee Middle Name,Payee Country,Payee Address Line 1,Payee Address Line 2,Payee Address City,Payee Address State,Payee Address Zip Code,Payee Occupation,Payee Employer,Credit Card Holder,End Recipient Id,End Recipient Type,End Recipient Last Name,End Recipient First Name,End Recipient Middle Name,End Recipient Country,End Recipient Address 1,End Recipient Address 2,End Recipient City,End Recipient State,End Recipient Zip Code,End Recipient Occupation,End Recipient Transaction Amount,End Recipient Transaction Description,Candidate/Ballot Question/Constitutional Amendment,Candidate/Measure Mentioned in the Independent Expenditure,Candidate Office Sought,Stance,Transaction Date,Transaction Amount,Election Type,Election Year,Transaction Description,Amended,Timed Report Name,Timed Report Filed Date,Report Name,Report Filed Date"
INVESTMENTS = "Filing Entity Id,Filing Entity Name ,Campaign Committee Name,Registration Type,Registration Subtype,Transaction ID,Transaction Type,Investment Name,Investment Account Number,Type of Institution/Person Holding Account Details,Institution/Person Holding Account Details Last Name,Institution/Person Holding Account Details First Name,Institution/Person Holding Account Details Middle Name,Institution/Person Holding Account Details Country,Institution/Person Holding Account Details Address 1,Institution/Person Holding Account Details Address 2,Institution/Person Holding Account Details City,Institution/Person Holding Account Details State,Institution/Person Holding Account Details Zip Code,Person Holding Account Details Occupation,Person Holding Account Details Employer,Transaction Date,Investment Transaction Amount,Person(s) Involved in Transaction,Profit/Loss,Election Type,Election Year,Investment Description,Amended,Timed Report Name,Timed Report Filed Date,Report Name,Report Filed Date"


def committee(id_column: str, name_column: str) -> dict:
    """The filing committee's columns, under the file's spelling of them"""
    return {
        id_column: "900001",
        name_column: "Friends of Testperson, Inc.",
        "Campaign Committee Name": "Friends of Testperson, Inc.",
        "Registration Type": "Candidate/Candidate Campaign Committee",
        "Amended": "N",
        "Report Filed Date": "02/06/2026",
    }


# the contribution file spells them Filing Entity ID and Filing Entity Name;
# the other two Filing Entity Id and "Filing Entity Name " (trailing space)
CONTRIBUTION_COMMITTEE = committee("Filing Entity ID", "Filing Entity Name")
COMMITTEE = committee("Filing Entity Id", "Filing Entity Name ")
REPORT = "2026 Jan 31 CCDR"

CONTRIBUTION_ROWS = [
    {
        **CONTRIBUTION_COMMITTEE,
        "Transaction Id": "700001",
        "Transaction Type": "Contribution",
        "Transaction Sub Type": "Itemized Contribution",
        "Contributor Type": "Individual",
        "Contributor Last Name": "Donor",
        "Contributor First Name": "Alex",
        "Contributor Middle Name": "Q",
        "Contributor Country": "UNITED STATES OF AMERICA",
        "Contributor Address Line 1": "1 Example St",
        "Contributor Address City": "Atlanta",
        "Contributor Address State": "GA",
        "Contributor Address Zip Code": '="30303"',
        "Contributor/Person Responsible for Loan Occupation": "Teacher",
        "Contributor/Person Responsible for Loan Employer": "Example School",
        "Regulated Entity": "No",
        "Transaction Date": "01/02/2026",
        "Transaction Amount": "$1,000.00",
        "Election Type": "Primary",
        "Election Year": "2026",
        "Disclosure Report Name": REPORT,
    },
    {
        **CONTRIBUTION_COMMITTEE,
        "Transaction Id": "700002",
        "Transaction Type": "Contribution",
        "Transaction Sub Type": "Itemized Contribution",
        "Contributor Type": "Corporation / Business / Unregistered Committee",
        "Contributor Last Name": "Example Industry PAC",
        "Contributor Country": "UNITED STATES OF AMERICA",
        "Contributor Address Line 1": "2 Example Rd",
        "Contributor Address City": "Macon",
        "Contributor Address State": "GA",
        "Contributor Address Zip Code": '="31210"',
        "Regulated Entity": "No",
        "Transaction Date": "01/03/2026",
        "Transaction Amount": "$2,500.00",
        "Election Type": "Primary",
        "Election Year": "2026",
        "Disclosure Report Name": REPORT,
    },
    {
        # a returned contribution: the committee pays the donor back
        **CONTRIBUTION_COMMITTEE,
        "Transaction Id": "700003",
        "Transaction Type": "Return Contribution",
        "Transaction Sub Type": "Itemized Contribution",
        "Contributor Type": "Individual",
        "Contributor Last Name": "Donor",
        "Contributor First Name": "Casey",
        "Contributor Country": "UNITED STATES OF AMERICA",
        "Contributor Address Line 1": "3 Example Ave",
        "Contributor Address City": "Savannah",
        "Contributor Address State": "GA",
        "Contributor Address Zip Code": '=""',
        "Regulated Entity": "No",
        "Transaction Date": "01/04/2026",
        "Transaction Amount": "($275.00)",
        "Election Type": "Primary",
        "Election Year": "2026",
        "Transaction Description": "Same-day refund to comply with O.C.G.A. § 21-5-35.",
        "Disclosure Report Name": REPORT,
    },
]

EXPENDITURE_ROWS = [
    {
        **COMMITTEE,
        "Transaction ID": "800001",
        "Transaction Type": "Expenditure",
        "Transaction Sub Type": "Itemized Expenditure",
        "Purpose": "Print Services",
        "Number of Unitemized Transactions": "1",
        "Payee Type": "Corporation / Business / Unregistered Committee",
        "Payee Last Name": "Example Print Shop",
        "Payee Country": "UNITED STATES OF AMERICA",
        "Payee Address Line 1": "10 Market St",
        "Payee Address City": "Athens",
        "Payee Address State": "GA",
        "Payee Address Zip Code": '="30601"',
        "Transaction Date": "01/09/2026",
        "Transaction Amount": "$250.00",
        "Election Type": "Primary",
        "Election Year": "2026",
        "Transaction Description": "Yard signs",
        "Report Name": REPORT,
    },
    {
        # an independent expenditure by a non-candidate committee
        **COMMITTEE,
        "Filing Entity Id": "900002",
        "Filing Entity Name ": "Example Action Fund",
        "Campaign Committee Name": "",
        "Registration Type": "Non-Candidate Committee",
        "Registration Sub-Type": "Independent Committee",
        "Transaction ID": "800002",
        "Transaction Type": "Independent Expenditure",
        "Purpose": "Independent Expenditure Supporting or Opposing Others",
        "Payee Type": "Corporation / Business / Unregistered Committee",
        "Payee Last Name": "Example Mailhouse",
        "Payee Country": "UNITED STATES OF AMERICA",
        "Payee Address Line 1": "20 Post Rd",
        "Payee Address City": "Des Moines",
        "Payee Address State": "IA",
        "Payee Address Zip Code": '="50309"',
        "Candidate/Ballot Question/Constitutional Amendment": "Candidate",
        "Candidate/Measure Mentioned in the Independent Expenditure": "Sam Sample",
        "Candidate Office Sought": "State Senator",
        "Stance": "Oppose",
        "Transaction Date": "01/10/2026",
        "Transaction Amount": "$5,000.00",
        "Election Type": "General",
        "Election Year": "2026",
        "Report Name": REPORT,
    },
    {
        # a returned expenditure: the vendor pays the committee back
        **COMMITTEE,
        "Transaction ID": "800003",
        "Transaction Type": "Return Expenditure",
        "Transaction Sub Type": "Itemized Expenditure",
        "Purpose": "Other",
        "Number of Unitemized Transactions": "1",
        "Payee Type": "Corporation / Business / Unregistered Committee",
        "Payee Last Name": "Example Sign Company",
        "Payee Country": "UNITED STATES OF AMERICA",
        "Payee Address Line 1": "30 Sign Way",
        "Payee Address City": "Tucson",
        "Payee Address State": "AZ",
        "Payee Address Zip Code": '="85701"',
        "Transaction Date": "01/11/2026",
        "Transaction Amount": "($42.50)",
        "Election Type": "Primary",
        "Election Year": "2026",
        "Transaction Description": "Overpayment returned",
        "Report Name": REPORT,
    },
]

INVESTMENT_ROWS = [
    {
        **COMMITTEE,
        "Transaction ID": str(600001 + i),
        "Transaction Type": "Investment",
        "Investment Name": name,
        "Investment Account Number": "xxxxxx3862",
        "Type of Institution/Person Holding Account Details": "Corporation / Business / Unregistered Committee",
        "Institution/Person Holding Account Details Last Name": "Example Bank",
        "Institution/Person Holding Account Details Country": "UNITED STATES OF AMERICA",
        "Institution/Person Holding Account Details Address 1": "40 Vault St",
        "Institution/Person Holding Account Details City": "Columbus",
        "Institution/Person Holding Account Details State": "GA",
        "Institution/Person Holding Account Details Zip Code": '="31909"',
        "Transaction Date": f"10/0{i + 1}/2025",
        "Investment Transaction Amount": amount,
        "Person(s) Involved in Transaction": "Friends of Testperson, Inc.",
        "Election Type": "Primary - 2026",
        "Election Year": "2026",
        "Investment Description": name,
        "Report Name": REPORT,
    }
    for i, (name, amount) in enumerate(
        [
            ("Certificate of Deposit", "$50,000.00"),
            ("Money Market", "$1,000.00"),
            ("Brokerage", "$221.39"),
        ]
    )
]


# legacy system (2005-2021) exports: the contribution search's CSV, in which
# every field is quoted, and the expenditure search's HTML table as the
# collector writes it to CSV. Dates carry a midnight time and amounts four
# decimals; a row has either a cash or an in-kind amount (Paid or Other), the
# other being 0.0000.
LEGACY_CONTRIBUTIONS = "FilerID,Type,LastName,FirstName,Address,City,State,Zip,PAC,Occupation,Employer,Date,Election,Election_Year,Cash_Amount,In_Kind_Amount,In_Kind_Description,Candidate_FirstName,Candidate_MiddleName,Candidate_LastName,Candidate_Suffix,Committee_Name"
LEGACY_EXPENDITURES = "FilerID,Key,Ref,Type,LastName,FirstName,Address,City,State,Zip,Occupation_or_Employer,Date,Purpose,Paid,Other,Election,Election_Year,Candidate_FirstName,Candidate_MiddleName,Candidate_LastName,Candidate_Suffix,Committee_Name"

LEGACY_CANDIDATE = {
    "FilerID": "C2019000990",
    "Candidate_FirstName": "Sam",
    "Candidate_MiddleName": "Q",
    "Candidate_LastName": "Sample",
    "Election": "Primary",
    "Election_Year": "2020",
    "Committee_Name": "Sam Sample for State House, Inc.",
}

LEGACY_CONTRIBUTION_ROWS = [
    {
        **LEGACY_CANDIDATE,
        "Type": "Monetary",
        "LastName": "Testperson",
        "FirstName": "Jane ",
        "Address": "6140 Example Court",
        "City": "Norcross",
        "State": "GA",
        "Zip": "30092",
        "Occupation": "Retired",
        "Employer": "None",
        "Date": "1/2/2020 12:00:00 AM",
        "Cash_Amount": "500.0000",
        "In_Kind_Amount": "0.0000",
    },
    {
        # an in-kind contribution: the money is in the second amount column
        **LEGACY_CANDIDATE,
        "Type": "In-Kind",
        "LastName": "Example Print Shop",
        "Address": "10 Market St",
        "City": "Athens",
        "State": "GA",
        "Zip": "30601",
        "Date": "1/5/2020 12:00:00 AM",
        "Cash_Amount": "0.0000",
        "In_Kind_Amount": "125.5000",
        "In_Kind_Description": "Yard signs",
    },
    {
        # a non-candidate committee's receipt
        "FilerID": "NC2018000098",
        "Type": "Monetary",
        "LastName": "Example Industry PAC, Inc.",
        "Address": "PO Box 6893",
        "City": "Gainesville",
        "State": "GA",
        "Zip": "30504",
        "Date": "9/18/2020 12:00:00 AM",
        "Election": "General",
        "Election_Year": "2020",
        "Cash_Amount": "250.0000",
        "In_Kind_Amount": "0.0000",
        "Committee_Name": "Example Leadership Fund",
    },
]

LEGACY_EXPENDITURE_ROWS = [
    {
        **LEGACY_CANDIDATE,
        "Key": "12",
        "Ref": "12",
        "Type": "Expenditure",
        "LastName": "Example Mailhouse",
        "Address": "20 Post Rd",
        "City": "Des Moines",
        "State": "IA",
        "Zip": "50309",
        "Date": "1/8/2020 12:00:00 AM",
        "Purpose": "Mailers",
        "Paid": "200.0000",
        "Other": "0.0000",
    },
    {
        # a credit card payment; the End Recipient rows that itemize what it
        # bought are made in tests/test_state_golden_rows.py
        "FilerID": "NC2009000118",
        "Key": "13",
        "Ref": "13",
        "Type": "Credit Card",
        "LastName": "Example Card Services",
        "Address": "PO Box 1",
        "City": "Wilmington",
        "State": "DE",
        "Zip": "19850",
        "Date": "1/20/2020 12:00:00 AM",
        "Purpose": "Card payment",
        "Paid": "54.4900",
        "Other": "0.0000",
        "Election": "",
        "Election_Year": "",
        "Committee_Name": "Example Leadership Fund",
    },
    {
        # an in-kind expenditure: the amount is in Other, Paid is zero
        **LEGACY_CANDIDATE,
        "Key": "14",
        "Ref": "14",
        "Type": "In-Kind",
        "LastName": "Example Caterer",
        "Address": "5 Food Ct",
        "City": "Macon",
        "State": "GA",
        "Zip": "31201",
        "Date": "1/21/2020 12:00:00 AM",
        "Purpose": "Volunteer lunch",
        "Paid": "0.0000",
        "Other": "75.0000",
    },
]

# what the credit card above bought: an End Recipient row, which repeats the
# parent's money and which the config filters out
LEGACY_END_RECIPIENT_ROW = {
    "FilerID": "NC2009000118",
    "Key": "205",
    "Ref": "13",
    "Type": "End Recipient",
    "LastName": "Example Newspaper",
    "Address": "1 Press Sq",
    "City": "New York",
    "State": "NY",
    "Zip": "10001",
    "Date": "1/20/2020 12:00:00 AM",
    "Purpose": "Online Subscription",
    "Paid": "0.0000",
    "Other": "19.4900",
    "Election": "",
    "Election_Year": "",
    "Committee_Name": "Example Leadership Fund",
}


def write(
    path: Path,
    header: str,
    rows: list[dict],
    encoding: str = "latin-1",
    quoting: int = csv.QUOTE_MINIMAL,
) -> None:
    """Write rows (dicts of header name to value, others blank) under header"""
    columns = header.split(",")
    unknown = {key for row in rows for key in row} - set(columns)
    if unknown:
        raise KeyError(f"{path.name}: not in header: {sorted(unknown)}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding=encoding) as f:
        writer = csv.writer(f, lineterminator="\r\n", quoting=quoting)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([row.get(column, "") for column in columns])


def ga() -> None:
    """One filing year of PeachFile files and one year of legacy exports"""
    year_directory = RAW_DIRECTORY / "ga" / "2026"
    write(year_directory / "contributions.csv", CONTRIBUTIONS, CONTRIBUTION_ROWS)
    write(year_directory / "expenditures.csv", EXPENDITURES, EXPENDITURE_ROWS)
    write(year_directory / "investments.csv", INVESTMENTS, INVESTMENT_ROWS)
    legacy_directory = RAW_DIRECTORY / "ga" / "2020"
    write(
        legacy_directory / "legacy_contributions.csv",
        LEGACY_CONTRIBUTIONS,
        LEGACY_CONTRIBUTION_ROWS,
        encoding="utf-8",
        quoting=csv.QUOTE_ALL,
    )
    write(
        legacy_directory / "legacy_expenditures.csv",
        LEGACY_EXPENDITURES,
        LEGACY_EXPENDITURE_ROWS,
        encoding="utf-8",
    )


if __name__ == "__main__":
    ga()
