"""Generate synthetic MT raw files that mirror the collector's file layouts.

All names, ids, addresses and amounts are fake. The columns are the ones
utils.collect.finance.montana writes (its FIELDS, flattened from the CERS
search JSON) and the value formats are copied from the 2024 files it
collected in November 2026: dates MM/DD/YYYY, amounts as plain decimals,
Y/N indicators, blank for null.

Each file has three rows, the number tests/test_state_configs.py expects.

Run from the repository root:
    uv run python tests/data/standardize/make_mt_fixtures.py
"""

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[3] / "src"))

from utils.collect.finance.montana import COLUMNS  # noqa: E402

RAW_DIRECTORY = Path(__file__).parent / "raw"

CANDIDATE = {
    "candidateId": "90001",
    "candidateName": "Testperson, Jane M",
    "politicalParty": "Democratic",
    "officeTitle": "House District No. 99",
    "electionYear": "2024",
}
COMMITTEE = {
    "committeeId": "80001",
    "committeeName": "Example Action PAC",
    "committeeType": "Independent",
    "electionYear": "2024",
}
INDIVIDUAL = {
    "entIdFrom": "70001",
    "entityTypeCode": "ND",
    "entityTypeDescr": "Individual",
    "entityLastName": "Donor",
    "entityFirstName": "Alex",
    "entityMiddleInitial": "B.",
    "entitySalutationDescr": "Ms.",
    "entityFullName": "Donor, Alex B.",
    "entityIsCorporationInd": "N",
    "entityAddrLn1": "100 Main St",
    "entityCity": "Helena",
    "entityState": "MT",
    "entityZip5": "59601",
    "occupationDescr": "Teacher",
    "employerDescr": "Example School District",
}
BUSINESS = {
    "entIdFrom": "70002",
    "entityTypeCode": "BS",
    "entityTypeDescr": "Business",
    "entityName": "Example Print Shop",
    "entityFullName": "Example Print Shop",
    "entityIsCorporationInd": "N",
    "entityAddrLn1": "200 Last Chance Gulch",
    "entityCity": "Helena",
    "entityState": "MT",
    "entityZip5": "59601",
}
PAC = {
    "entIdFrom": "70003",
    "entityTypeCode": "IC",
    "entityTypeDescr": "Independent Committee",
    "entityName": "Sample Industry PAC",
    "entityFullName": "Sample Industry PAC",
    "entityCommitteeId": "80002",
    "entityCommitteeTypeDescr": "Independent",
    "entityIsCorporationInd": "N",
    "entityAddrLn1": "PO Box 1",
    "entityCity": "Billings",
    "entityState": "MT",
    "entityZip5": "59101",
}
FLAGS = {
    "refundInd": "N",
    "corpFundsInd": "N",
    "electioneeringInd": "N",
    "candidateContrInd": "N",
    "previousTransactionInd": "N",
}


def contribution(trans_id: str, amount: str, date: str, **fields) -> dict:
    return {
        "transId": trans_id,
        "reportId": "60001",
        "transTypeCode": "9",
        "transTypeDescr": "Individual Contributions",
        "scheduleCode": "A",
        "lineItemCompositeCode": "9,C5,A",
        "lineItemCompositeDescr": "Individual Contributions",
        "amountTypeCode": "PM",
        "amountTypeDescr": "Primary",
        "cashAmt": amount,
        "inKindAmt": "0.0",
        "totalAmt": amount,
        "datePaidStr": date,
        **FLAGS,
        **fields,
    }


def expenditure(trans_id: str, amount: str, date: str, **fields) -> dict:
    return {
        "transId": trans_id,
        "reportId": "60002",
        "transTypeCode": "2",
        "transTypeDescr": "All Other Expenditures",
        "scheduleCode": "B",
        "lineItemCompositeCode": "2,C5,B",
        "lineItemCompositeDescr": "All Other Expenditures",
        "amountTypeCode": "GN",
        "amountTypeDescr": "General",
        "cashAmt": amount,
        "inKindAmt": "0.0",
        "totalAmt": amount,
        "datePaidStr": date,
        **FLAGS,
        **fields,
    }


CANDIDATE_CONTRIBUTIONS = [
    contribution("1000001", "250.0", "03/07/2024", **CANDIDATE, **INDIVIDUAL),
    # an in-kind contribution from a PAC
    {
        **contribution("1000002", "400.0", "04/01/2024", **CANDIDATE, **PAC),
        "transTypeCode": "5",
        "transTypeDescr": "Independent Committee Contributions",
        "lineItemCompositeCode": "5,C5,A",
        "lineItemCompositeDescr": "Independent Committee Contributions",
        "cashAmt": "0.0",
        "inKindAmt": "400.0",
        "descriptionDescr": "Printing",
    },
    # a refund the candidate paid back to the contributor
    {
        **contribution("1000003", "50.0", "05/02/2024", **CANDIDATE, **INDIVIDUAL),
        "transTypeCode": "11",
        "transTypeDescr": "Refunds",
        "lineItemCompositeCode": "11,C5,A",
        "lineItemCompositeDescr": "Refunds",
        "refundInd": "Y",
    },
]

COMMITTEE_CONTRIBUTIONS = [
    contribution(
        f"100001{i + 1}",
        f"{1000 + i}.0",
        f"06/1{i}/2024",
        **COMMITTEE,
        **{
            **INDIVIDUAL,
            "entIdFrom": f"7001{i}",
            "entityLastName": f"Donor{i}",
            "entityFullName": f"Donor{i}, Alex B.",
        },
    )
    for i in range(3)
]

CANDIDATE_EXPENDITURES = [
    expenditure(
        "2000001",
        "3090.0",
        "10/23/2024",
        **CANDIDATE,
        **BUSINESS,
        purposeDescr="Campaign Radio Ads",
        expenditurePaidCommPlatform="Radio",
        expenditurePaidCommQuantity="182 30 second campaign ads",
    ),
    expenditure("2000002", "20.5", "10/25/2024", **CANDIDATE, **BUSINESS),
    expenditure(
        "2000003",
        "500.0",
        "10/26/2024",
        **CANDIDATE,
        **{
            **INDIVIDUAL,
            "entIdFrom": "70004",
            "entityFullName": "Worker, Sam",
            "entityLastName": "Worker",
            "entityFirstName": "Sam",
            "entityMiddleInitial": "",
            "entitySalutationDescr": "",
        },
        purposeDescr="Canvassing",
    ),
]

COMMITTEE_EXPENDITURES = [
    expenditure(
        "2000011",
        "12000.0",
        "10/01/2024",
        **COMMITTEE,
        **BUSINESS,
        purposeDescr="Mailers",
        transTypeCode="17",
        transTypeDescr="Independent Expenditures",
        lineItemCompositeCode="17,C6,B",
        lineItemCompositeDescr="Independent Expenditures",
        candidateIssue="Testperson, Jane M",
    ),
    expenditure("2000012", "75.25", "10/02/2024", **COMMITTEE, **BUSINESS),
    expenditure("2000013", "1500.0", "10/03/2024", **COMMITTEE, **PAC),
]


def write(path: Path, rows: list[dict]) -> None:
    """Write rows (dicts of column to value, others blank) with the header"""
    unknown = {key for row in rows for key in row} - set(COLUMNS)
    if unknown:
        raise KeyError(f"not collector columns: {sorted(unknown)}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def mt() -> None:
    """Montana CERS searches, as utils.collect.finance.montana writes them"""
    directory = RAW_DIRECTORY / "mt" / "2024"
    write(directory / "candidate_contributions.csv", CANDIDATE_CONTRIBUTIONS)
    write(directory / "committee_contributions.csv", COMMITTEE_CONTRIBUTIONS)
    write(directory / "candidate_expenditures.csv", CANDIDATE_EXPENDITURES)
    write(directory / "committee_expenditures.csv", COMMITTEE_EXPENDITURES)


if __name__ == "__main__":
    mt()
