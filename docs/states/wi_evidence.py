"""Reproduce the data claims behind the Wisconsin config (wi.yaml)

Each check prints the claim's id from docs/states/wi.md, what the config or
PR says, and what the files in --raw-directory show. Run it on a download
made with the collector, for example:

    uv run cft collect -s wi --start-date 2024-10-01 --end-date 2024-10-31 -d data
    uv run python docs/states/wi_evidence.py --raw-directory data/raw/wi

The config's counts were taken from several samples (see the header of
wi.yaml), so a count measured on a different sample will differ; what should
hold on any sample is the shape of each claim (all rows, none, a small
share). The script prints the files it read and their sha256 so that a
result can be tied to exact files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path

import pandas as pd
import yaml

CONFIG = (
    Path(__file__).resolve().parents[2] / "src/utils/standardize/finance/config/wi.yaml"
)
CONTRIBUTOR_ID = "Contributor Entity ID (-> Related Payer Entity ID if applicable)"
CONTRIBUTOR_NAME = "Contributor Name (-> Related Payer Name if applicable)"
IE_CATEGORIES = [
    "Independent Expenditure",
    "Incurred Independent Expenditure",
    "Incurred Independent Expenditure Paid",
    "Issue Ad",
]
KINDS = ("receipts", "disbursements", "conduit_contributions")

CHECKS: list[tuple[str, Callable]] = []


def check(claim_id: str) -> Callable:
    """Register a check under the claim id it reproduces"""

    def register(function: Callable) -> Callable:
        CHECKS.append((claim_id, function))
        return function

    return register


def sha256(path: Path) -> str:
    """The file's sha256, to tie a result to exact bytes"""
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read(path: Path) -> pd.DataFrame:
    """A raw file as strings, blanks kept as empty strings"""
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")


def share(part: int, whole: int) -> str:
    """'part of whole (percent)'"""
    if whole == 0:
        return "0 of 0"
    return f"{part:,} of {whole:,} ({part / whole:.1%})"


def counts(series: pd.Series) -> str:
    """Value counts as 'value n, value n'; blanks shown as (blank)"""
    values = series.replace("", "(blank)").value_counts()
    return ", ".join(f"{value} {n:,}" for value, n in values.items())


def unmapped(series: pd.Series, mapping: dict) -> str:
    """Non-blank values the enum map does not list, with counts"""
    values = series[(series != "") & ~series.isin(list(mapping))]
    return counts(values) if len(values) else "none"


class Data:
    """The raw files of one download and the config's enum maps"""

    def __init__(self, raw: Path) -> None:
        """Read every transaction file under raw, and committees.csv"""
        self.raw = raw
        self.files = {kind: sorted(raw.glob(f"*/{kind}_*.csv")) for kind in KINDS}
        self.frames = {
            kind: (
                pd.concat([read(p) for p in paths], ignore_index=True)
                if paths
                else pd.DataFrame()
            )
            for kind, paths in self.files.items()
        }
        committees = raw / "committees.csv"
        self.committees = read(committees) if committees.exists() else None
        self.config = yaml.safe_load(CONFIG.read_text())

    def enums(self, form: str) -> dict:
        """The form's enum_mapper (YAML anchors already resolved)"""
        return self.config[form].get("enum_mapper", {})

    @property
    def receipts(self) -> pd.DataFrame:
        """All receipts rows"""
        return self.frames["receipts"]

    @property
    def disbursements(self) -> pd.DataFrame:
        """All disbursements rows"""
        return self.frames["disbursements"]

    @property
    def conduits(self) -> pd.DataFrame:
        """All conduit contributions rows"""
        return self.frames["conduit_contributions"]

    def transactions(self) -> list[tuple[str, pd.DataFrame]]:
        """(kind, rows) for each transaction type that has files"""
        return [(kind, frame) for kind, frame in self.frames.items() if len(frame)]


@check("D01")
def same_columns(data: Data) -> tuple[str, str]:
    """Reproduce claim D01: (claimed, measured)"""
    expected = data.config["transactions"]["column_order"]
    results = []
    for paths in data.files.values():
        for path in paths:
            header = list(read(path).columns)
            results.append(header == expected)
    return (
        "every transaction file has the same 61 columns",
        f"{sum(results)} of {len(results)} files match column_order "
        f"({len(expected)} columns)",
    )


@check("D02")
def receipts_filer(data: Data) -> tuple[str, str]:
    """Reproduce claim D02: (claimed, measured)"""
    frame = data.receipts
    payee = (frame["Payee Name"] == frame["Registrant Name"]).sum()
    contributor = (frame[CONTRIBUTOR_NAME] == frame["Registrant Name"]).sum()
    return (
        "receipts: the Payee is the Registrant in 100,000 of 100,000 rows",
        f"Payee Name = Registrant Name in {share(payee, len(frame))}; "
        f"Contributor Name = Registrant Name in {share(contributor, len(frame))}",
    )


@check("D03")
def disbursements_filer(data: Data) -> tuple[str, str]:
    """Reproduce claim D03: (claimed, measured)"""
    frame = data.disbursements
    contributor = (frame[CONTRIBUTOR_NAME] == frame["Registrant Name"]).sum()
    payee = (frame["Payee Name"] == frame["Registrant Name"]).sum()
    return (
        "disbursements: the Contributor is the Registrant in 80,657 of 80,685 "
        "(2024)",
        f"Contributor Name = Registrant Name in {share(contributor, len(frame))}; "
        f"Payee Name = Registrant Name in {share(payee, len(frame))}",
    )


@check("D04")
def conduit_parties(data: Data) -> tuple[str, str]:
    """Reproduce claim D04: (claimed, measured)"""
    frame = data.conduits
    n = len(frame)
    conduit = (frame["Registrant Type"] == "Conduit").sum()
    individual = (frame["Payee Entity Type"] == "Individual").sum()
    final = (frame["Final Recipient Type"] == "Registrant").sum()
    in_receipts = 0
    if len(data.receipts):
        # the candidate's own report of the same money: same individual, same
        # amount and date, and the conduit named as Related Entity
        receipts = data.receipts[
            data.receipts["Transaction Category"] == "Conduit Contribution"
        ]
        keys = set(
            zip(
                receipts[CONTRIBUTOR_NAME].str.lower(),
                receipts["Payee Name"].str.lower(),
                receipts["Amount"],
                receipts["Date"],
            )
        )
        in_receipts = sum(
            key in keys
            for key in zip(
                frame["Payee Name"].str.lower(),
                frame["Final Recipient"].str.lower(),
                frame["Amount"],
                frame["Date"],
            )
        )
    return (
        "conduit file: Contributor is the conduit, Payee the individual whose "
        "money it was, Final Recipient the candidate committee (12,344 of "
        "12,344)",
        f"Registrant Type Conduit {share(conduit, n)}; Payee Individual "
        f"{share(individual, n)}; Final Recipient a Registrant "
        f"{share(final, n)}; same individual, candidate, amount and date in "
        f"the receipts files {share(in_receipts, n)}",
    )


@check("D05")
def ids_unique(data: Data) -> tuple[str, str]:
    """Reproduce claim D05: (claimed, measured)"""
    parts = []
    every = []
    for kind, frame in data.transactions():
        parts.append(f"{kind} {frame['ID'].is_unique}")
        every.append(frame["ID"])
    combined = pd.concat(every)
    return (
        "ID is unique per row in every file looked at",
        "unique within type: "
        + ", ".join(parts)
        + f"; across types: {combined.is_unique} ({len(combined):,} rows)",
    )


@check("D06")
def dates(data: Data) -> tuple[str, str]:
    """Reproduce claim D06: (claimed, measured)"""
    parts = []
    for kind, paths in data.files.items():
        good = in_range = total = 0
        for path in paths:
            frame = read(path)
            match = re.search(r"_(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})", path.name)
            parsed = pd.to_datetime(frame["Date"], format="%m/%d/%Y", errors="coerce")
            good += parsed.notna().sum()
            total += len(frame)
            if match:
                low, high = (pd.Timestamp(d) for d in match.groups())
                in_range += parsed.between(low, high).sum()
        parts.append(
            f"{kind}: MM/DD/YYYY {share(good, total)}, inside the file's "
            f"requested date range {share(in_range, total)}"
        )
    return (
        "Date is MM/DD/YYYY and is the transaction date (the date the "
        "download filters on)",
        "; ".join(parts),
    )


@check("D07")
def amounts(data: Data) -> tuple[str, str]:
    """Reproduce claim D07: (claimed, measured)"""
    parts = []
    for kind, frame in data.transactions():
        plain = frame["Amount"].str.fullmatch(r"\d+(\.\d+)?").sum()
        value = pd.to_numeric(frame["Amount"], errors="coerce")
        parts.append(
            f"{kind}: plain numbers {share(plain, len(frame))}, negative "
            f"{(value < 0).sum()}, zero {(value == 0).sum()}, total "
            f"${value.sum():,.2f}"
        )
    return (
        "amounts are plain numbers, none negative; 29 of 100,000 "
        "contributions and 51 of 80,685 disbursements are 0.00",
        "; ".join(parts),
    )


@check("D08")
def anonymous_ids(data: Data) -> tuple[str, str]:
    """Reproduce claim D08: (claimed, measured)"""
    parts = []
    for id_column, name_column in [
        (CONTRIBUTOR_ID, CONTRIBUTOR_NAME),
        ("Payee Entity ID", "Payee Name"),
    ]:
        for kind, frame in data.transactions():
            for entity_id in ("1", "2"):
                rows = frame[frame[id_column] == entity_id]
                if len(rows):
                    names = counts(rows[name_column])
                    parts.append(
                        f"{kind} {id_column.split()[0]} id {entity_id}: "
                        f"{len(rows):,} rows ({names})"
                    )
    return (
        "entity ids 1 and 2 are the site's 'Anonymous' placeholders (1,392 "
        "and 121 rows of the October sample)",
        "; ".join(parts) or "no rows with id 1 or 2",
    )


@check("D09")
def categories(data: Data) -> tuple[str, str]:
    """Reproduce claim D09: (claimed, measured)"""
    forms = {
        "receipts": "receipts",
        "disbursements": "disbursements",
        "conduit_contributions": "conduit_contributions",
    }
    parts = []
    for kind, frame in data.transactions():
        mapping = data.enums(forms[kind])["transaction_type"]
        parts.append(
            f"{kind}: [{counts(frame['Transaction Category'])}] not in the map: "
            f"{unmapped(frame['Transaction Category'], mapping)}"
        )
    return ("Transaction Category values, each mapped by its form", "; ".join(parts))


@check("D10")
def entity_types(data: Data) -> tuple[str, str]:
    """Reproduce claim D10: (claimed, measured)"""
    mapping = data.enums("receipts")["donor--transactor_type"]
    parts = []
    for kind, frame in data.transactions():
        for column in ("Contributor Entity Type", "Payee Entity Type"):
            parts.append(
                f"{kind} {column.split()[0]}: [{counts(frame[column])}] not in "
                f"the map: {unmapped(frame[column], mapping)}"
            )
    return ("Contributor and Payee entity types", "; ".join(parts))


@check("D11")
def registrant_types(data: Data) -> tuple[str, str]:
    """Reproduce claim D11: (claimed, measured)"""
    mapping = data.enums("receipts")["recipient--transactor_type_specific"]
    parts = []
    for kind, frame in data.transactions():
        parts.append(
            f"{kind}: [{counts(frame['Registrant Type'])}] not in the map: "
            f"{unmapped(frame['Registrant Type'], mapping)}"
        )
    return (
        "Registrant Type is blank only for segregated funds' rows (2,099 of "
        "80,685 disbursements)",
        "; ".join(parts),
    )


@check("D12")
def parties(data: Data) -> tuple[str, str]:
    """Reproduce claim D12: (claimed, measured)"""
    mapping = data.enums("receipts")["recipient--party"]
    frame = data.receipts
    return (
        "Registrant Party in contributions: Democratic 22,459, Republican "
        "6,426, Non-Partisan 504, ... of 29,473 rows with a party",
        f"[{counts(frame['Registrant Party'])}] not in the map: "
        f"{unmapped(frame['Registrant Party'], mapping)}",
    )


@check("D13")
def related_entity_on_ies(data: Data) -> tuple[str, str]:
    """Reproduce claim D13: (claimed, measured)"""
    frame = data.disbursements
    parts = []
    for category, rows in frame.groupby("Transaction Category"):
        named = (rows["Related Entity ID"] != "").sum()
        if named or category in IE_CATEGORIES:
            parts.append(f"{category} {share(named, len(rows))}")
    return (
        "Related Entity is the supported/opposed committee on 3,390 of 3,475 "
        "IE and all 708 Incurred IE rows; none of 587 '... Paid' or 11 Issue "
        "Ad; 4 Filing Fees",
        "rows naming a Related Entity, by category: " + "; ".join(parts),
    )


@check("D14")
def related_entity_on_conduit_receipts(data: Data) -> tuple[str, str]:
    """Reproduce claim D14: (claimed, measured)"""
    frame = data.receipts
    rows = frame[frame["Transaction Category"] == "Conduit Contribution"]
    conduits = set()
    if data.committees is not None:
        committees = data.committees
        conduits = set(
            committees.loc[
                committees["Registrant Type"].str.startswith("Conduit"),
                "Registrant Name",
            ].str.lower()
        )
    is_conduit = rows["Related Entity"].str.lower().isin(conduits).sum()
    return (
        "on a receipt in the Conduit Contribution category, Related Entity is "
        "the conduit (938 of 938)",
        f"Related Entity named {share((rows['Related Entity'] != '').sum(), len(rows))}"
        f"; named a registrant whose type is Conduit in committees.csv "
        f"{share(is_conduit, len(rows))}",
    )


@check("D15")
def reports(data: Data) -> tuple[str, str]:
    """Reproduce claim D15: (claimed, measured)"""
    parts = []
    for kind, frame in data.transactions():
        listed = frame["Reports"].str.count(r"\(ID: \d+\)")
        several = listed > 1
        parts.append(
            f"{kind}: on two or more reports {share(several.sum(), len(frame))},"
            f" on none {share((listed == 0).sum(), len(frame))}"
        )
    return (
        "a row lists the report(s) it is on: 839 of 100,000 contributions on "
        "two; 4 of 100,000 and 103 of 80,685 disbursements on none",
        "; ".join(parts),
    )


@check("D16")
def stances(data: Data) -> tuple[str, str]:
    """Reproduce claim D16: (claimed, measured)"""
    frame = data.disbursements
    stance = frame[frame["Support Stance"] != ""]
    return (
        "Support Stance is set on 51 of 80,685 disbursements, all referendum "
        "spending, always AGAINST",
        f"set on {share(len(stance), len(frame))}: [{counts(stance['Support Stance'])}]"
        f" categories [{counts(stance['Transaction Category'])}]",
    )


@check("D17")
def entity_ids_across_registrants(data: Data) -> tuple[str, str]:
    """Reproduce claim D17: (claimed, measured)"""
    frame = data.receipts
    per_id = frame[frame[CONTRIBUTOR_ID] != ""].groupby(CONTRIBUTOR_ID)["Registrant ID"]
    spread = per_id.nunique()
    return (
        "26,178 of the 58,036 contributor entity ids in the October 2024 "
        "sample appear under more than one registrant",
        f"{share((spread > 1).sum(), len(spread))} contributor entity ids",
    )


@check("D18")
def committee_ids_both_sides(data: Data) -> tuple[str, str]:
    """Reproduce claim D18: (claimed, measured)"""
    receipts, disbursements = data.receipts, data.disbursements
    filer_ids: dict[str, set] = {}
    for frame, id_column in [
        (receipts, "Payee Entity ID"),
        (disbursements, CONTRIBUTOR_ID),
    ]:
        for registrant, entity_id in zip(
            frame["Registrant Name"].str.lower(), frame[id_column]
        ):
            filer_ids.setdefault(registrant, set()).add(entity_id)
    paid = disbursements[disbursements["Payee Entity Type"] == "Registrant"]
    paid = paid[paid["Payee Name"].str.lower().isin(filer_ids)]
    pairs = paid.groupby(paid["Payee Name"].str.lower())["Payee Entity ID"].agg(set)
    same = sum(bool(ids & filer_ids[name]) for name, ids in pairs.items())
    one_filer_id = sum(len(ids) == 1 for ids in filer_ids.values())
    return (
        "a committee has the same entity id whether it files or is paid (571 "
        "of 576 committees seen on both sides)",
        f"registrants with one entity id as filer {share(one_filer_id, len(filer_ids))}; "
        f"committees paid in disbursements whose payee id equals their filer id "
        f"{share(same, len(pairs))} (matched by name)",
    )


@check("D19")
def committees_file(data: Data) -> tuple[str, str]:
    """Reproduce claim D19: (claimed, measured)"""
    frame = data.committees
    if frame is None:
        return ("committees.csv", "not downloaded")
    mapping = data.enums("committees")["transactor_type_specific"]
    leading_zero = frame["Registrant ID"].str.startswith("0").sum()
    na = (frame["Candidate Name"] == "N/A").sum()
    multi = frame["Ballot events"].str.count("\n").ge(1).sum()
    duplicates = frame[frame["Registrant ID"].duplicated(keep=False)]
    return (
        "10,359 rows, 10,358 distinct ids (0900000 twice); 9,907 ids with a "
        "leading zero; 23 types all mapped; 3,251 'N/A' candidates; 3 rows "
        "with two ballot events",
        f"{len(frame):,} rows, {frame['Registrant ID'].nunique():,} distinct ids "
        f"(repeated: {', '.join(sorted(set(duplicates['Registrant ID']))) or 'none'}); "
        f"leading zero {share(leading_zero, len(frame))}; types "
        f"{frame['Registrant Type'].nunique()}, not in the map: "
        f"{unmapped(frame['Registrant Type'], mapping)}; 'N/A' candidate {na:,}; "
        f"rows with a line break in Ballot events {multi:,}",
    )


@check("D20")
def registrant_entity_collisions(data: Data) -> tuple[str, str]:
    """Reproduce claim D20: (claimed, measured)"""
    frame = data.committees
    if frame is None:
        return ("registrant ids colliding with entity ids", "not downloaded")
    no_zero = set(
        frame.loc[~frame["Registrant ID"].str.startswith("0"), "Registrant ID"]
    )
    entity_ids = set()
    for _, frame in data.transactions():
        for column in (CONTRIBUTOR_ID, "Payee Entity ID", "Related Entity ID"):
            entity_ids |= set(frame[column])
    entity_ids.discard("")
    return (
        "452 registrant ids have no leading zero, and 9 equal an entity id "
        "in a 0.7% sample of entities",
        f"{len(no_zero):,} registrant ids without a leading zero; "
        f"{len(no_zero & entity_ids):,} equal one of the {len(entity_ids):,} "
        "entity ids in these transaction files",
    )


@check("D21")
def related_office(data: Data) -> tuple[str, str]:
    """Reproduce claim D21: (claimed, measured)"""
    frame = data.receipts
    parts = []
    for registrant_type, rows in frame.groupby("Registrant Type"):
        parts.append(
            f"{registrant_type or '(blank)'} "
            f"{share((rows['Related Office'] != '').sum(), len(rows))}"
        )
    return (
        "Related Office is set for 20,328 of 20,378 State Candidate "
        "contribution rows and no PAC or party row",
        "receipts with a Related Office, by Registrant Type: " + "; ".join(parts),
    )


@check("D22")
def complete_downloads(data: Data) -> tuple[str, str]:
    """Reproduce claim D22: (claimed, measured)"""
    log = data.raw / "_downloads.jsonl"
    if not log.exists():
        return ("downloads complete", "no _downloads.jsonl")
    records = [json.loads(line) for line in log.read_text().splitlines()]
    latest = {record["path"]: record for record in records if record.get("path")}
    checked = mismatched = truncated = 0
    for path, record in latest.items():
        if "expected_rows" not in record:
            continue
        frame = read(data.raw / path)
        checked += 1
        mismatched += len(frame) != record["expected_rows"]
        truncated += frame["Comment"].str.contains("Further download stopped").sum()
    return (
        "every file holds the rows the site's count promised and no " "cut-off marker",
        f"{checked} files checked against the logged count: {mismatched} differ; "
        f"cut-off marker rows: {truncated}",
    )


@check("D23")
def final_recipient(data: Data) -> tuple[str, str]:
    """Reproduce claim D23: (claimed, measured)"""
    parts = []
    for kind, frame in data.transactions():
        set_rows = (frame["Final Recipient"] != "").sum()
        parts.append(f"{kind} {share(set_rows, len(frame))}")
    return (
        "Final Recipient is set on 5,143 disbursements and every conduit row",
        "rows with a Final Recipient: " + "; ".join(parts),
    )


@check("D24")
def unused_columns(data: Data) -> tuple[str, str]:
    """Reproduce claim D24: (claimed, measured)"""
    frame = data.disbursements
    return (
        "Communication Date is set on 1 of 80,685 disbursements; Transaction "
        "Purpose is blank on 2,215 of 2,454 rows of one day",
        f"disbursements with a Communication Date "
        f"{share((frame['Communication Date'] != '').sum(), len(frame))}; with a "
        f"Transaction Purpose {share((frame['Transaction Purpose'] != '').sum(), len(frame))}",
    )


@check("D25")
def in_kind_mirrors(data: Data) -> tuple[str, str]:
    """Reproduce claim D25: (claimed, measured)"""
    receipts = data.receipts[data.receipts["Transaction Category"] == "In-Kind"]
    disbursements = data.disbursements[
        data.disbursements["Transaction Category"] == "In-Kind"
    ]
    # the receipt's Contributor (the giver) is the disbursement's Payee, on
    # the same filer's report, for the same amount and date
    keys = set(
        zip(
            receipts["Registrant ID"],
            receipts[CONTRIBUTOR_NAME].str.lower().str.strip(),
            receipts["Amount"],
            receipts["Date"],
        )
    )
    mirrored = sum(
        key in keys
        for key in zip(
            disbursements["Registrant ID"],
            disbursements["Payee Name"].str.lower().str.strip(),
            disbursements["Amount"],
            disbursements["Date"],
        )
    )
    return (
        "an In-Kind disbursement is the filer's offsetting entry for an "
        "in-kind contribution it received (PR: 'pairs like a transfer')",
        f"In-Kind disbursements whose Payee, filer, amount and date equal an "
        f"In-Kind receipt's Contributor, filer, amount and date: "
        f"{share(mirrored, len(disbursements))} (In-Kind receipts: {len(receipts):,})",
    )


@check("D26")
def incurred_then_paid(data: Data) -> tuple[str, str]:
    """Reproduce claim D26: (claimed, measured)"""
    frame = data.disbursements
    incurred = frame[
        frame["Transaction Category"] == "Incurred Independent Expenditure"
    ]
    paid = frame[
        frame["Transaction Category"] == "Incurred Independent Expenditure Paid"
    ]
    keys = set(
        zip(
            incurred["Registrant ID"],
            incurred["Payee Name"].str.lower().str.strip(),
            incurred["Amount"],
        )
    )
    matched = sum(
        key in keys
        for key in zip(
            paid["Registrant ID"],
            paid["Payee Name"].str.lower().str.strip(),
            paid["Amount"],
        )
    )
    return (
        "'Incurred Independent Expenditure' and '... Paid' are both mapped "
        "to independent_expenditure",
        f"'... Paid' rows with the same filer, payee and amount as an "
        f"'Incurred' row: {share(matched, len(paid))} (Incurred rows: "
        f"{len(incurred):,}, total ${pd.to_numeric(incurred['Amount']).sum():,.2f}; "
        f"Paid total ${pd.to_numeric(paid['Amount']).sum():,.2f})",
    )


def main() -> None:
    """Print each claim next to what the files show"""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--raw-directory", type=Path, required=True)
    parser.add_argument("--only", nargs="*", help="claim ids to run, e.g. D04 D09")
    args = parser.parse_args()

    data = Data(args.raw_directory)
    print(f"config: {CONFIG}")
    print(f"raw: {args.raw_directory.resolve()}")
    for paths in data.files.values():
        for path in paths:
            print(f"  {path.relative_to(args.raw_directory)}  {sha256(path)[:16]}")
    print()
    for claim_id, function in CHECKS:
        if args.only and claim_id not in args.only:
            continue
        claimed, measured = function(data)
        print(f"[{claim_id}] claimed:  {claimed}")
        print(f"      measured: {measured}\n")


if __name__ == "__main__":
    main()
