"""Generate synthetic Wisconsin raw files that mirror the real file layouts

All names, ids, addresses and amounts are fake. Layouts (copied from the CSV
exports of https://campaignfinance.wi.gov, 2026-11-30, see
utils/collect/finance/wisconsin.py):
- <year>/receipts_*.csv, <year>/disbursements_*.csv and
  <year>/conduit_contributions_*.csv: the transactions export, 61 columns,
  the same for every transaction type. The payer is in the Contributor
  columns and the party paid in the Payee columns.
- committees.csv: the registrants export, 14 columns.
Dates are MM/DD/YYYY; amounts plain numbers; multi-line values (a registrant's
address, two reports) are quoted.
"""

import csv
from pathlib import Path

TRANSACTION_COLUMNS = [
    "ID",
    "Date",
    "Amount",
    "Comment",
    "Contributor Entity ID (-> Related Payer Entity ID if applicable)",
    "Contributor Name (-> Related Payer Name if applicable)",
    "Contributor Entity Type",
    "Contributor Address 1",
    "Contributor Address 2",
    "Contributor City",
    "Contributor State",
    "Contributor Zip",
    "Contributor Country",
    "Contributor Occupation",
    "Payee Entity ID",
    "Payee Name",
    "Payee Entity Type",
    "Payee Address 1",
    "Payee Address 2",
    "Payee City",
    "Payee State",
    "Payee Zip",
    "Payee Country",
    "Transaction Type ID",
    "Transaction Type",
    "Transaction Category ID",
    "Transaction Category",
    "Transaction Purpose ID",
    "Transaction Purpose",
    "Related Entity ID",
    "Related Entity",
    "Related Entity Type",
    "Related Entity Address 1",
    "Related Entity Address 2",
    "Related Entity City",
    "Related Entity State",
    "Related Entity Zip",
    "Related Entity Country",
    "Final Recipient ID",
    "Final Recipient",
    "Final Recipient Type",
    "Final Recipient Address 1",
    "Final Recipient Address 2",
    "Final Recipient City",
    "Final Recipient State",
    "Final Recipient Zip",
    "Final Recipient Country",
    "Communication Date",
    "Support Stance",
    "Related Ballot Event ID",
    "Related Ballot Event Name",
    "Related Ballot Event Date",
    "Related Office",
    "Related District",
    "Related Branch",
    "Registrant ID",
    "Registrant Name",
    "Registrant Address",
    "Registrant Type",
    "Registrant Party",
    "Reports",
]

COMMITTEE_COLUMNS = [
    "Registrant ID",
    "Registrant Name",
    "Registrant Address",
    "Registrant Email",
    "Registrant Phone",
    "Registrant Registration date",
    "Registrant Type",
    "Candidate Name",
    "Registrant Party",
    "Registrant Status",
    "Reports submitted",
    "Exempt",
    "Has a segregated fund",
    "Ballot events",
]

# the fake entities
CANDIDATE_COMMITTEE = {
    "entity_id": "900001",
    "registrant_id": "0190001",
    "name": "Friends of Sam Sample",
    "address": "100 Main St",
    "city": "Madison",
    "zip": "53703",
    "type": "State Candidate",
    "party": "Democratic",
    "event": ("2024 Fall General", "11/05/2024", "State Assembly"),
    "district": "State Assembly, District No. 65",
}
PAC = {
    "entity_id": "900002",
    "registrant_id": "0590002",
    "name": "Example Industry PAC",
    "address": "200 Market St",
    "city": "Milwaukee",
    "zip": "53202",
    "type": "PAC",
    "party": "",
}
IE_COMMITTEE = {
    "entity_id": "1190003",
    "registrant_id": "1190003",
    "name": "Badger Action Fund",
    "address": "300 Capitol Sq",
    "city": "Madison",
    "zip": "53703",
    "type": "Independent Expenditure Committee",
    "party": "",
}
CONDUIT = {
    "entity_id": "900004",
    "registrant_id": "0990004",
    "name": "Example Conduit Direct Givers",
    "address": "400 Water St",
    "city": "Milwaukee",
    "zip": "53202",
    "type": "Conduit",
    "party": "",
}


def transaction(**values: str) -> list[str]:
    """One transaction row: every column blank unless given"""
    unknown = set(values) - set(TRANSACTION_COLUMNS)
    if unknown:
        raise KeyError(f"not transaction columns: {sorted(unknown)}")
    return [values.get(column, "") for column in TRANSACTION_COLUMNS]


def filer_columns(committee: dict, side: str) -> dict[str, str]:
    """The Payee (side "Payee") or Contributor columns for a committee, plus
    the Registrant columns, which always describe the filer"""
    prefix = "Contributor" if side == "Contributor" else "Payee"
    name_column = (
        "Contributor Name (-> Related Payer Name if applicable)"
        if side == "Contributor"
        else "Payee Name"
    )
    id_column = (
        "Contributor Entity ID (-> Related Payer Entity ID if applicable)"
        if side == "Contributor"
        else "Payee Entity ID"
    )
    columns = {
        id_column: committee["entity_id"],
        name_column: committee["name"],
        f"{prefix} Entity Type": "Registrant",
        f"{prefix} Address 1": committee["address"],
        f"{prefix} City": committee["city"],
        f"{prefix} State": "WI",
        f"{prefix} Zip": committee["zip"],
        "Registrant ID": committee["registrant_id"],
        "Registrant Name": committee["name"],
        "Registrant Address": (
            f"{committee['address']}\n{committee['city']}, WI {committee['zip']}"
        ),
        "Registrant Type": committee["type"],
        "Registrant Party": committee["party"],
    }
    if "event" in committee:
        event_name, event_date, office = committee["event"]
        columns.update(
            {
                "Related Ballot Event ID": "115",
                "Related Ballot Event Name": event_name,
                "Related Ballot Event Date": event_date,
                "Related Office": office,
                "Related District": committee["district"],
                "Related Branch": committee["district"],
            }
        )
    return columns


RECEIPTS = [
    # a contribution that came through a conduit: Related Entity is the conduit
    transaction(
        **filer_columns(CANDIDATE_COMMITTEE, "Payee"),
        ID="12000001",
        Date="10/03/2024",
        Amount="50",
        **{
            "Contributor Entity ID (-> Related Payer Entity ID if applicable)": "700001",
            "Contributor Name (-> Related Payer Name if applicable)": "Jane Q Testperson",
            "Contributor Entity Type": "Individual",
            "Contributor Address 1": "1 Example St",
            "Contributor City": "Madison",
            "Contributor State": "WI",
            "Contributor Zip": "53703",
            "Contributor Occupation": "Teacher",
            "Transaction Type ID": "1",
            "Transaction Type": "Contribution",
            "Transaction Category ID": "11",
            "Transaction Category": "Conduit Contribution",
            "Related Entity ID": CONDUIT["entity_id"],
            "Related Entity": CONDUIT["name"],
            "Related Entity Type": "Registrant",
            "Reports": "2025 January Continuing (ID: 131511)",
        },
    ),
    # an in-kind contribution from a PAC
    transaction(
        **filer_columns(CANDIDATE_COMMITTEE, "Payee"),
        ID="12000002",
        Date="10/10/2024",
        Amount="300",
        Comment="Yard signs",
        **{
            "Contributor Entity ID (-> Related Payer Entity ID if applicable)": PAC[
                "entity_id"
            ],
            "Contributor Name (-> Related Payer Name if applicable)": PAC["name"],
            "Contributor Entity Type": "Registrant",
            "Contributor Address 1": PAC["address"],
            "Contributor City": PAC["city"],
            "Contributor State": "WI",
            "Contributor Zip": PAC["zip"],
            "Transaction Type ID": "1",
            "Transaction Type": "Contribution",
            "Transaction Category ID": "43",
            "Transaction Category": "In-Kind",
            "Reports": (
                "2025 January Continuing (ID: 131511)\n"
                "2025 January Continuing Receipt - 72-Hour (ID: 131512)"
            ),
        },
    ),
    # an anonymous contribution to the PAC: entity id 1 is the placeholder
    transaction(
        **filer_columns(PAC, "Payee"),
        ID="12000003",
        Date="10/15/2024",
        Amount="20.5",
        **{
            "Contributor Entity ID (-> Related Payer Entity ID if applicable)": "1",
            "Contributor Name (-> Related Payer Name if applicable)": "Anonymous",
            "Contributor Entity Type": "Anonymous",
            "Transaction Type ID": "1",
            "Transaction Type": "Contribution",
            "Transaction Category ID": "9",
            "Transaction Category": "Monetary",
            "Reports": "2025 January Continuing (ID: 131600)",
        },
    ),
]

DISBURSEMENTS = [
    # a payment to a vendor
    transaction(
        **filer_columns(CANDIDATE_COMMITTEE, "Contributor"),
        ID="12000004",
        Date="10/04/2024",
        Amount="1250.75",
        Comment="Mailers",
        **{
            "Payee Entity ID": "800001",
            "Payee Name": "Example Print Shop",
            "Payee Entity Type": "Business",
            "Payee Address 1": "5 Press Ave",
            "Payee City": "Green Bay",
            "Payee State": "WI",
            "Payee Zip": "54301",
            "Transaction Type ID": "2",
            "Transaction Type": "Disbursement",
            "Transaction Category ID": "9",
            "Transaction Category": "Monetary",
            "Transaction Purpose ID": "77",
            "Transaction Purpose": "Printing - Mailers",
            "Reports": "2025 January Continuing (ID: 131511)",
        },
    ),
    # an independent expenditure against a candidate
    transaction(
        **filer_columns(IE_COMMITTEE, "Contributor"),
        ID="12000005",
        Date="10/20/2024",
        Amount="5000",
        **{
            "Payee Entity ID": "800002",
            "Payee Name": "Example Media LLC",
            "Payee Entity Type": "Business",
            "Payee City": "Chicago",
            "Payee State": "IL",
            "Payee Zip": "60601",
            "Transaction Type ID": "2",
            "Transaction Type": "Disbursement",
            "Transaction Category ID": "30",
            "Transaction Category": "Independent Expenditure",
            "Transaction Purpose": "Media - TV",
            "Related Entity ID": CANDIDATE_COMMITTEE["entity_id"],
            "Related Entity": CANDIDATE_COMMITTEE["name"],
            "Related Entity Type": "Registrant",
            "Related Entity City": "Madison",
            "Related Entity State": "WI",
            "Communication Date": "10/22/2024",
            "Support Stance": "AGAINST",
            "Related Ballot Event ID": "115",
            "Related Ballot Event Name": "2024 Fall General",
            "Related Ballot Event Date": "11/05/2024",
            "Related Office": "State Assembly",
            "Related District": "State Assembly, District No. 65",
            "Related Branch": "State Assembly, District No. 65",
            "Reports": "2024 Fall Pre-Election (ID: 131700)",
        },
    ),
    # a contribution returned to its donor
    transaction(
        **filer_columns(CANDIDATE_COMMITTEE, "Contributor"),
        ID="12000006",
        Date="10/25/2024",
        Amount="100",
        **{
            "Payee Entity ID": "700002",
            "Payee Name": "Alex Donor",
            "Payee Entity Type": "Individual",
            "Payee City": "Madison",
            "Payee State": "WI",
            "Payee Zip": "53703",
            "Transaction Type ID": "2",
            "Transaction Type": "Disbursement",
            "Transaction Category ID": "36",
            "Transaction Category": "Return Receipt",
            "Reports": "2025 January Continuing (ID: 131511)",
        },
    ),
]

CONDUIT_CONTRIBUTIONS = [
    transaction(
        **filer_columns(CONDUIT, "Contributor"),
        ID=str(12000007 + i),
        Date=f"10/1{i}/2024",
        Amount=amount,
        Comment="2024 General",
        **{
            "Payee Entity ID": f"70001{i}",
            "Payee Name": f"Chris Member{i}",
            "Payee Entity Type": "Individual",
            "Payee City": "Appleton",
            "Payee State": "WI",
            "Payee Zip": "54911",
            "Transaction Type ID": "3",
            "Transaction Type": "Conduit Contribution",
            "Transaction Category ID": "27"
            if category == "Conduit Contribution"
            else "104",
            "Transaction Category": category,
            "Final Recipient ID": CANDIDATE_COMMITTEE["entity_id"],
            "Final Recipient": CANDIDATE_COMMITTEE["name"],
            "Final Recipient Type": "Registrant",
            "Final Recipient City": "Madison",
            "Final Recipient State": "WI",
            "Reports": "2025 January Continuing (ID: 131800)",
        },
    )
    for i, (amount, category) in enumerate(
        [
            ("250", "Conduit Contribution"),
            ("75", "Conduit Contribution"),
            ("40", "Redirected"),
        ]
    )
]

COMMITTEES = [
    [
        CANDIDATE_COMMITTEE["registrant_id"],
        CANDIDATE_COMMITTEE["name"],
        "100 Main St\nMadison, WI 53703, United States",
        "sam@example.com",
        "6085550100",
        "02/29/2024",
        "State Candidate  -> Personal Campaign Committee",
        "Sam Sample",
        "Democratic",
        "Approved",
        "4",
        "No",
        "No",
        "2026 Fall General (Date: 11/03/2026, Type: Election) - State Assembly"
        " / State Assembly, District No. 65",
    ],
    [
        PAC["registrant_id"],
        PAC["name"],
        "200 Market St\nMilwaukee, Wisconsin 53202, United States",
        "treasurer@example.com",
        "414-555-0100",
        "06/04/1999",
        "PAC  -> Resident",
        "N/A",
        "'-",
        "Approved",
        "40",
        "No",
        "Yes",
        "",
    ],
    [
        CONDUIT["registrant_id"],
        CONDUIT["name"],
        "400 Water St\nMilwaukee, WI 53202",
        "conduit@example.com",
        "4145550101",
        "01/15/2010",
        "Conduit ",
        "N/A",
        "",
        "Terminated",
        "12",
        "No",
        "No",
        "",
    ],
]


def write(path: Path, header: list[str], rows: list[list[str]]) -> None:
    """Write a CSV the way the site does: comma separated, quoted when needed"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def write_fixtures(root: Path) -> None:
    """Write one file per form under root/wi"""
    state = root / "wi"
    write(
        state / "2024" / "receipts_2024-10-01_2024-10-16.csv",
        TRANSACTION_COLUMNS,
        RECEIPTS,
    )
    write(
        state / "2024" / "disbursements_2024-10-01_2024-10-31.csv",
        TRANSACTION_COLUMNS,
        DISBURSEMENTS,
    )
    write(
        state / "2024" / "conduit_contributions_2024-10-01_2024-10-31.csv",
        TRANSACTION_COLUMNS,
        CONDUIT_CONTRIBUTIONS,
    )
    write(state / "committees.csv", COMMITTEE_COLUMNS, COMMITTEES)


if __name__ == "__main__":
    write_fixtures(Path(__file__).parent / "raw")
