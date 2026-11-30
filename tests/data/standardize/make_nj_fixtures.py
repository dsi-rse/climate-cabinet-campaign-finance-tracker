"""Generate synthetic New Jersey raw files in the layout the collector writes

All names, addresses, ids and amounts are fake. The layout is the one
src/utils/collect/finance/new_jersey.py writes: one CSV per grid per election
year under <year>/, whose columns are the JSON keys ELEC's search grids
request (copied from the search pages' DataTables definitions) plus
ELECTION_YEAR and, for entities, ENTITY_LIST. Value formats follow the grids:
names surname first, one-line addresses, dates as "2024-01-15T00:00:00",
signed amounts (a refund is negative).
"""

import csv
from pathlib import Path

NJ_CONTRIBUTIONS = [
    "CONTRIBUTOR",
    "Address",
    "EMP_NAME",
    "EmployerAddress",
    "OccupationName",
    "CAND_NAME",
    "ContributorType",
    "ContributionType",
    "CONT_DATE",
    "CONT_AMT",
    "CONTRIB_S",
    "ELECTION_YEAR",
]

NJ_EXPENDITURES = [
    "PAYEE",
    "Address",
    "CAND_NAME",
    "EXPENSE_DESC",
    "PAYEE_TYPE",
    "CHECK_NUM",
    "CK_DATE",
    "CK_AMT",
    "ENTITY_S",
    "ELECTION_YEAR",
]

NJ_ENTITIES = [
    "ENTITYNAME",
    "LOCATION",
    "OFFICE",
    "PARTY",
    "ELECTIONTYPE",
    "ELECTIONYEAR",
    "ENTITY_S",
    "ELECTION_YEAR",
    "ENTITY_LIST",
]

CONTRIBUTION_ROWS = [
    {
        "CONTRIBUTOR": "TESTPERSON, JANE Q",
        "Address": "1 EXAMPLE ST, TRENTON, NJ 08608",
        "EMP_NAME": "EXAMPLE SCHOOL",
        "EmployerAddress": "2 SCHOOL RD, TRENTON, NJ 08608",
        "OccupationName": "TEACHERS",
        "CAND_NAME": "SAMPLE, SAM S",
        "ContributorType": "INDIVIDUAL",
        "ContributionType": "MONETARY",
        "CONT_DATE": "2024-03-07T00:00:00",
        "CONT_AMT": "250.0",
        "CONTRIB_S": "700001",
        "ELECTION_YEAR": "2024",
    },
    {
        "CONTRIBUTOR": "EXAMPLE INDUSTRY PAC",
        "Address": "PO BOX 100, NEWARK, NJ 07102",
        "EMP_NAME": "",
        "EmployerAddress": "",
        "OccupationName": "",
        "CAND_NAME": "FRIENDS OF TESTPERSON",
        "ContributorType": "PROFESSIONAL/ TRADE ASSOC/ PAC",
        "ContributionType": "IN-KIND",
        "CONT_DATE": "2024-05-01T00:00:00",
        "CONT_AMT": "1200.0",
        "CONTRIB_S": "700002",
        "ELECTION_YEAR": "2024",
    },
    {
        # a refund is a negative amount in the contribution grid
        "CONTRIBUTOR": "DONOR, CASEY",
        "Address": "3 MAIN ST, CAMDEN, NJ 08102",
        "EMP_NAME": "RETIRED",
        "EmployerAddress": "",
        "OccupationName": "RETIRED",
        "CAND_NAME": "SAMPLE, SAM S",
        "ContributorType": "INDIVIDUAL",
        "ContributionType": "REFUND",
        "CONT_DATE": "2024-06-15T00:00:00",
        "CONT_AMT": "-115.0",
        "CONTRIB_S": "700003",
        "ELECTION_YEAR": "2024",
    },
]

EXPENDITURE_ROWS = [
    {
        "PAYEE": "EXAMPLE PRINT SHOP",
        "Address": "10 PRESS AVE, TRENTON, NJ 08608",
        "CAND_NAME": "SAMPLE, SAM S",
        "EXPENSE_DESC": "CAMPAIGN LITERATURE",
        "PAYEE_TYPE": "BUSINESS/CORP",
        "CHECK_NUM": "1006",
        "CK_DATE": "2024-04-02T00:00:00",
        "CK_AMT": "1455.43",
        "ENTITY_S": "900001",
        "ELECTION_YEAR": "2024",
    },
    {
        "PAYEE": "SAMPLEPERSON, ALEX",
        "Address": "4 OAK LN, PRINCETON, NJ 08540",
        "CAND_NAME": "SAMPLE, SAM S",
        "EXPENSE_DESC": "CONSULTING",
        "PAYEE_TYPE": "INDIVIDUAL",
        "CHECK_NUM": "",
        "CK_DATE": "2024-04-20T00:00:00",
        "CK_AMT": "500.0",
        "ENTITY_S": "900001",
        "ELECTION_YEAR": "2024",
    },
    {
        "PAYEE": "FRIENDS OF TESTPERSON",
        "Address": "PO BOX 200, NEWARK, NJ 07102",
        "CAND_NAME": "EXAMPLE COUNTY DEMOCRATIC COMMITTEE",
        "EXPENSE_DESC": "_",
        "PAYEE_TYPE": "CANDIDATE COMMITTEE",
        "CHECK_NUM": "2201",
        "CK_DATE": "2024-10-10T00:00:00",
        "CK_AMT": "2500.0",
        "ENTITY_S": "900003",
        "ELECTION_YEAR": "2024",
    },
]

ENTITY_ROWS = [
    {
        "ENTITYNAME": "SAMPLE, SAM S",
        "LOCATION": "25TH LEGISLATIVE DISTRICT",
        "OFFICE": "STATE ASSEMBLY",
        "PARTY": "DEMOCRAT",
        "ELECTIONTYPE": "GENERAL",
        "ELECTIONYEAR": "2024",
        "ENTITY_S": "900001",
        "ELECTION_YEAR": "2024",
        "ENTITY_LIST": "candidate",
    },
    {
        "ENTITYNAME": "FRIENDS OF TESTPERSON",
        "LOCATION": "TRENTON",
        "OFFICE": "JOINT CANDIDATES CMTE",
        "PARTY": "REPUBLICAN",
        "ELECTIONTYPE": "PRIMARY",
        "ELECTIONYEAR": "2024",
        "ENTITY_S": "900002",
        "ELECTION_YEAR": "2024",
        "ENTITY_LIST": "candidate",
    },
    {
        "ENTITYNAME": "EXAMPLE COUNTY DEMOCRATIC COMMITTEE",
        "LOCATION": "EXAMPLE COUNTY",
        "OFFICE": "COUNTY DEM PARTY",
        "PARTY": "COMM-NOT QUALIFIED",
        "ELECTIONTYPE": "GENERAL",
        "ELECTIONYEAR": "2024",
        "ENTITY_S": "900003",
        "ELECTION_YEAR": "2024",
        "ENTITY_LIST": "pac",
    },
]


def write(path: Path, columns: list[str], rows: list[dict]) -> None:
    """Write rows as the collector does: a header, then one row per record"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_fixtures(root: Path) -> None:
    """Write one election year's three files"""
    year_directory = root / "nj" / "2024"
    write(
        year_directory / "contributions_2024.csv", NJ_CONTRIBUTIONS, CONTRIBUTION_ROWS
    )
    write(year_directory / "expenditures_2024.csv", NJ_EXPENDITURES, EXPENDITURE_ROWS)
    write(year_directory / "entities_2024.csv", NJ_ENTITIES, ENTITY_ROWS)


if __name__ == "__main__":
    write_fixtures(Path(__file__).parent / "raw")
