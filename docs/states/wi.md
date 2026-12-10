# Wisconsin: evidence for the collector and config

This file records where every value in `src/utils/standardize/finance/config/wi.yaml` and the
collector `src/utils/collect/finance/wisconsin.py` came from, so that a reviewer can check each
one. It was written on 2026-12-10, after PR #183, by re-downloading the data and re-measuring
every count the config cites, and by reading the documents listed below. The PR's own session
transcript is https://claude.ai/code/session_01REwQjRY2t5bS8BGKpyp5GU (the same session wrote
all five state PRs).

Evidence types used below:

- **DOC**: a document says so; the link, section and a short quote are given.
- **DATA**: a measurement on the raw files; `docs/states/wi_evidence.py` reproduces it (claim ids `D01`–`D26`).
- **UI**: what the state's website shows; how to see it is given.
- **INFERRED**: reasoning from other evidence, stated.
- **ASSUMED**: no evidence found. These are the review queue.

Status: **holds**; **holds, comment wrong** (the mapping is right but the reason given is not);
**gap** (values the config doesn't map); **wrong** (the mapping misstates who paid whom or
counts money twice); **open** (needs a decision or more evidence).

## 1. Sources

| Id | Source | What it is | Checked |
|---|---|---|---|
| S1 | https://campaignfinance.wi.gov/browse-data/transactions | The public transaction search ("Sunshine"). Prints the § 11.1304(12) commercial-use notice. | collector run 2026-12-10 |
| S2 | https://campaignfinance.wi.gov/faqs | FAQ: download limit, converted history, registrant types. | read 2026-12-10 |
| S3 | `/api/data-download/transactions`, `/api/data-download/committees`, `/api/trpc/publicFrontendApi.getTransactionsTotalCount` on campaignfinance.wi.gov | The endpoints behind the "Download Results" button. The PR says it found them by reading the site's JavaScript. | called by `cft collect`, 2026-12-10 |
| S4 | https://docs.legis.wisconsin.gov/statutes/statutes/11.pdf | Wis. Stat. ch. 11, "Updated 2023-24", published 12-4-26. | read 2026-12-10 |
| S5 | https://ethics.wi.gov/Resources/Committee%20Upload%20Template.xlsx | The filers' upload template; its "Cont. Categories" and "Disb. Categories" sheets define every Transaction Category. Last updated 2026-02-13, per https://campaignfinance.wi.gov/resources. | read 2026-12-10 |
| S6 | https://docs.legis.wisconsin.gov/code/admin_code/eth/1.pdf | Wis. Admin. Code ETH 1. | read by a research agent only |
| S7 | https://ethics.wi.gov/Pages/CampaignFinance/ViewReports.aspx and https://ethics.wi.gov/Resources/Post%20Sunshine%20Launch%20Auditing.pdf | Sunshine "was introduced in 2025"; "launched ... in August". | read by a research agent only |
| S8 | https://ethics.wi.gov/Resources/Party%20&%20LCC%20Webinar%202025%20%20Nov%205.pdf, slides 68–69 | Filers' view of amending a report. | read by a research agent only |
| S9 | https://ethics.wi.gov/Resources/ "CF Overview" manuals (State Candidate, PACs, Party and LC, IE, Conduits, Recall: October 2026) | The Commission's committee manuals. No public definition of the download's columns exists. The Commission says a Sunshine user guide is coming. | listed, not read |

The "read by a research agent only" rows were found and quoted by a subagent. The quotes from
S2, S4 and S5 used below were re-read directly. S6–S8 were not, so open them before relying on
them. None of the sources has an archived copy yet. Saving S2, S5 and the S4 sections to the
Wayback Machine would protect against the site changing.

## 2. Get a sample yourself

**In a browser (about 5 minutes).** Open S1, filter transaction dates to 10/01/2024–10/31/2024
and the type to Conduit Contribution (2,222 rows, under the 100,000-row download limit), and
press "Download Results". The filter labels weren't checked for this file, so expect to look
for them. The CSV should have the 61 columns in `column_order`, in that order.

**With the collector (43 seconds, 75 MB):**

```sh
uv run cft collect -s wi --start-date 2024-10-01 --end-date 2024-10-31 -d data
uv run python docs/states/wi_evidence.py --raw-directory data/raw/wi
uv run cft standardize --states wi -d "$PWD/data"
```

The whole of 2024 took 3 min 57 s (414 MB, 18 files). The evidence script needs about 2 GB of
memory on it, and standardize about 1.1 GB.

**Files these results come from** (sha256 prefixes; the script prints them):

| Download, 2026-12-10 | Files | Rows |
|---|---|---|
| October 2024 | `receipts_2024-10-01_2024-10-16` 87c344d6, `_10-17_10-24` fda1cc31, `_10-25_10-31` 6c813802; `disbursements_…` 0554afc7; `conduit_contributions_…` 30eb5fa1; `committees.csv` 08b6c54d | 157,254 / 14,677 / 2,222; 10,362 registrants |
| All of 2024 | 16 receipts files, 1 disbursements, 1 conduit | 942,846 / 80,695 / 12,344 |

The October row counts equal the PR's exactly. The PR's counts for all of 2024's disbursements
and conduits are within 10 rows of the 2024 download (80,685 vs 80,695; 12,344 vs 12,344).
Several of the config's counts were taken from "the first 100,000 of 157,254" October
contributions, which is the cut-off download, in an order that isn't defined. Those counts
can't be reproduced exactly, so only their shape is compared below.

**Rows to trace on the site** (step 4 of the review: find these in the filer's report on S1 and
compare who paid whom):

| What | Raw rows | Report |
|---|---|---|
| In-kind gift, two copies | receipt `12349460`: Democratic Party of Wisconsin → Deb 4 Assembly 58, $641.33, 10/31/2024; disbursement `12349523`: Deb 4 Assembly 58 → Democratic Party of Wisconsin, same amount and date | Deb 4 Assembly 58, "2025 January Continuing (ID: 132437)" |
| Conduit contribution, two copies | conduit `7108`: Wisconsin Hospitals Conduit → Ryan Natzke, Final Recipient Friends of Pat Snyder, $250, 10/31/2024; receipt `10645159`: Ryan Natzke → Friends of Pat Snyder, $250, 10/31/2024 | the conduit's report and Friends of Pat Snyder's report |
| Conduit money to a federal candidate | conduit `9276899`: WDA Direct Giver Program → Michael Grady, Final Recipient Hovde for Wisconsin, $500 | "2025 January Continuing (ID: 88750)" |

## 3. Claims

Line numbers are in `wi.yaml` on `add-wisconsin` at 84fb654. Counts in the "Re-measured"
column are from the 2024 download unless marked Oct.

### Who filed, who paid whom

| Id | Decision | Evidence | Re-measured 2026-12-10 | Status |
|---|---|---|---|---|
| C01 | Each transaction type is saved to its own files; every file has the same 61 columns, read by position (`column_order`, l.358) | DATA D01 | 18 of 18 files match | holds |
| C02 | `receipts`: `reported_by: recipient`; Contributor = donor, Payee = recipient (l.432) | DATA D02 | Payee = Registrant on 942,846 of 942,846 rows | holds |
| C03 | `disbursements`: `reported_by: donor`; same columns (l.545) | DATA D03 | Contributor = Registrant on 80,695 of 80,695 rows. Payee = Registrant on 28, which the config calls "refunds and transfers the registrant received"; not checked | holds |
| C04 | No `transaction_direction`: the payer is always in the Contributor columns (l.15) | DATA D02, D03 | as C02, C03 | holds |
| C05 | **`conduit_contributions`: donor = the conduit, recipient = the Payee (an individual), `transaction_type: contribution`** (l.607–631) | DATA D04; DOC S4 § 11.0101(7): a conduit "receives a contribution of money from an individual ... and releases the contribution to a committee at the direction of the contributor"; § 11.1106(1): such a contribution "is to be reported by the committee as a contribution from the individual who made the contribution and not as a contribution from the conduit" | Payee is an Individual on 12,344 of 12,344 rows; Final Recipient is a registrant on 12,344 of 12,344. Standardized, row 9276899 reads "WDA Direct Giver Program paid Michael Grady $500, contribution". On 1,396 of 2,222 October rows, the same individual, candidate and amount appear as a receipt | **wrong**: the money went individual → conduit → candidate, but the config records the conduit paying the individual. The config's own comment says the Payee is "the individual whose money it was". Where the candidate is a state registrant, the money is already in `receipts`. See section 4 |
| C06 | **`disbursements`: `In-Kind` → `in_kind_contribution`, donor = the filer, recipient = the Payee** (l.570). The PR says the copies pair "like a transfer" | DATA D25; DOC S5, Cont. Categories, IK: "This category does not add to your cash balance. Do not add an offsetting disbursement." S2: "data filed prior to August 19, 2025, may look slightly different than data filed in Sunshine" | 4,720 of 5,193 In-Kind disbursements are the mirror of an In-Kind receipt: the receipt's giver is the disbursement's Payee, on the same filer, amount and date. Trace row: party → candidate as a receipt, candidate → party as a disbursement | **wrong**: the offsetting entry is CFIS-era bookkeeping (Sunshine filers are told not to add one), not a second gift. Mapped this way, each in-kind gift appears twice, once in each direction, so deduplication can't pair the copies |
| C07 | `Non-Monetary` (14) and `Recall In-kind` (12) disbursements → `in_kind_contribution` | none | not checked | ASSUMED; probably the same offsetting entry as C06 |

### Dates, amounts, ids

| Id | Decision | Evidence | Re-measured | Status |
|---|---|---|---|---|
| C08 | `Date` is the transaction date, `%m/%d/%Y` (l.111) | DATA D06; INFERRED: the download filters on it, and the file has no filing date | MM/DD/YYYY on every row; every row falls inside its file's requested range | holds (format). That it's the transaction date and not a report date is inferred; tracing a row confirms it |
| C09 | `Amount` is `amount`, positive (l.116) | DATA D07; UI: the PR compared October totals with the site's "Stats for this search" | Oct: receipts $81,521,206.45, disbursements $113,916,606.42, conduits $2,052,341.01, the same as the PR's site figures. No negatives; 1,849 zeros in 2024 receipts | holds |
| C10 | `ID` is `source_identifier` (l.107) | DATA D05 | unique across all 1,035,885 rows of 2024, across types | holds |
| C11 | Amendments: the export holds the current version of each row, with no superseded rows (header l.35; collector docstring) | DOC S8 (filers edit transactions in an "Amending" state, and a "View Revisions History" link exists); nothing public on the export | no repeated IDs (D05), which is consistent but not proof | **open**: true of the filer's view; not shown for the download. Test: download a period, wait for an amendment to a report in it, download again |
| C12 | Entity ids `1` and `2` are nulled as donor_id / recipient_id (l.68) | DATA D08 | id 1 = "Anonymous" (21,687 rows); id 2 = "Unitemized" (18 contributor rows, 121 payee rows) | holds, comment wrong: id 2 is "Unitemized", not "Anonymous". Nulling both is still right |
| C13 | Transactions use entity ids; the committees form maps no id, because Registrant IDs and entity ids collide (header l.19; issue #179) | DATA D17, D18, D20 | 71,199 of 266,338 contributor ids appear under more than one registrant; 476 of 483 committees have the same entity id as filer and as payee; **109** of the 452 registrant ids with no leading zero equal an entity id in 2024 (the config says 9, in a 0.7% sample) | holds, and the collision is larger than stated |

### Value mappings

| Id | Decision | Evidence | Re-measured | Status |
|---|---|---|---|---|
| C14 | `receipts` `transaction_type` map (l.442) | DATA D09 | Oct: every value mapped. 2024: **256 rows unmapped**: Recall 241, Recall In-kind 12, Recall Monetary 1, Incurred Independent Expenditure Forgiven 1, Incurred Obligation Forgiven 1. Standardize on 2024 reports 260 coerced values (these plus C19) | **gap**: the PR's "0 coerced values" was October only |
| C15 | `Loan Forgiven` → `contribution` (l.448) | DOC S4 § 11.0101(8)(a)1 (a contribution includes a "loan"); S5 lists LF as a contribution category; S6 ETH 1.33(2) (agent-read) | 92 rows | holds |
| C16 | `Local Office` → `other`, in receipts and disbursements (l.453, l.585) | DOC S5: LOC is for a committee "being used for both state and local office", when "this contribution counts against the contribution limit for the local office"; LOD is a disbursement "for the local campaign" | 584 receipts, 209 disbursements | **open**: these are ordinary contributions and expenses for a local race; `contribution` / `expense` look closer than `other` |
| C17 | `Incurred Obligation` → `other`, `Incurred Obligation Paid` → `expense` (l.569, l.584) | DOC S5: IO "does not subtract from your cash balance"; IOP is "a payment of a previously reported incurred obligation" | 106 / 77 rows | holds |
| C18 | **`Incurred Independent Expenditure` and `Incurred Independent Expenditure Paid` both → `independent_expenditure`** (l.577–578) | DOC S5: IIE is for "incurring an obligation for an independent expenditure", and IIEP is its payment. DATA D26 | 427 of 587 "Paid" rows have the same filer, payee and amount as an "Incurred" row (2024: $499,492.18 incurred, $286,896.94 paid) | **wrong**: a paid incurred IE is counted twice. The incurred row should be mapped like `Incurred Obligation` (`other`) |
| C19 | Entity type maps (l.463–480) | DATA D10 | **"Staff Exclusive Entity"** on 2 contributor rows is unmapped | gap (small) |
| C20 | `Segregated Fund` → Organization / `Political Fund`; comment: "a corporation's or union's political fund" (l.455) | DOC S4 § 11.1104(6): "a segregated fund established and administered by a political party or legislative campaign committee"; § 11.1112: corporations and unions "may make a contribution to a segregated fund" | Segregated Fund filers have a blank Registrant Type on every row (1,711 receipts, 2,099 disbursements) | holds, comment wrong: the fund belongs to a party or LCC. Its filer rows get no `transactor_type_specific` |
| C21 | Registrant Type map (l.483) | DOC S2 lists "state candidate committees, political parties, legislative campaign committees, political action committees, independent expenditure committees, state recall committees, state referendum committees, and conduits", plus "Unregistered Express Advocacy". DATA D11 | every value mapped | holds. Choices like LCC → `Caucus` and Conduit → `Committee` are judgment calls |
| C22 | Party map; Non-Partisan → null (l.500) | DATA D12 | every value mapped | holds. Non-Partisan → null is a choice |
| C23 | Affected party only on IE categories, from Related Entity (l.84) | DATA D13, D14 | IE 3,390 of 3,475; Incurred IE 708 of 708; Paid 0 of 587; Issue Ad 0 of 11; Filing Fees 4 of 4. On receipts in the Conduit Contribution category, Related Entity is a conduit on 10,724 of 10,724 | holds; matches the PR's figures exactly |
| C24 | `influence_type`: AGAINST → negative, FOR → positive (l.523) | DATA D16; UI (the PR: "FOR is the site's other option") | 51 rows, all AGAINST, all Referendum | holds for AGAINST; FOR is ASSUMED (the UI claim wasn't checked) |

### Committees form

| Id | Decision | Evidence | Re-measured | Status |
|---|---|---|---|---|
| C25 | `Ballot events` regex gives year, office and district; "one event per row except 3 rows that list two" (l.648–653) | DATA D19 | 10,362 rows. **103 of 7,160** non-blank values don't match: 99 list two events on two lines (mostly 2026 primary + general), and recall events start "Recall …" with no year. Standardized: 7,057 committees have an office | **wrong** count. Those committees get no office or year. Matching only the first line would fix most of them |
| C26 | `Candidate Name` "N/A" → null (l.656) | DATA D19 | 3,251 | holds |
| C27 | 23 Registrant Type values → type and specific type (l.663–711) | DATA D19 | 23, all mapped | holds |
| C28 | Registrant ID not mapped (l.638) | as C13 | 10,361 distinct ids in 10,362 rows; 0900000 twice | holds; the open decision is #179 |

### Not mapped, by choice

| Id | Column | Evidence | Re-measured | Status |
|---|---|---|---|---|
| C29 | Final Recipient (the vendor behind a reimbursement; the candidate behind a conduit row) | DATA D23 | 5,207 disbursements; every conduit row | holds. For conduits this column holds the real recipient (C05) |
| C30 | Related Office / District (the candidate committee's own race) | DATA D21 | 205,246 of 205,955 State Candidate receipts; no others | holds |
| C31 | Communication Date; Transaction Purpose; Reports | DATA D24, D15 | 1 row with a Communication Date; Purpose blank on 939 of 80,695 disbursements; 103 disbursements on no report | holds |

### Collector

| Id | Claim | Evidence | Re-measured | Status |
|---|---|---|---|---|
| C32 | Downloads are cut off at 99,999 rows, with a marker row | DOC S2: "the maximum number of results you can download at a single time is 100,000"; the PR saw a 100,000-row file ending in the marker | DATA D22: no file over the limit, every file's rows equal the site's count, no marker rows | holds. The limit is 100,000 counting the marker row |
| C33 | "replaced by the 'Sunshine' application in 2026" (collector docstring) | DOC S7: introduced in 2025, launched in August | none | **wrong** year (docstring only) |
| C34 | Reports may not be used commercially (collector docstring) | DOC S4 § 11.1304(12): "No information copied from such reports and statements may be sold or utilized by any person for any commercial purpose." Also printed on S1 and S2 | none | holds. Relevant to `DataPolicy.md` |
| C35 | Year folders use the transaction date; `year_filter_filepath_regex: ^(\d{4})/` | DATA D06 | every row inside its file's range | holds |

## 4. Findings for the PR

1. **Conduit rows misstate who paid whom (C05).** Every conduit row is standardized as the conduit paying an individual. The real flow is individual → conduit → candidate committee. When the candidate is a state registrant, the candidate's own report already lists the same money from the individual (§ 11.1106(1)). Options: drop the form, since the money is in `receipts`; map Payee → donor and Final Recipient → recipient, accepting duplication where the candidate is a state registrant (`reported_by` can't say "a third party filed this"); or keep the rows only for Final Recipients that aren't state registrants (such as federal candidates). This needs your decision, and the golden row `test_wi_conduit_contribution_is_the_conduits_report` pins the current mapping.
2. **In-kind gifts are recorded twice, once in each direction (C06).** 4,720 of 5,193 In-Kind disbursements in 2024 are the receiving committee's offsetting entry. They should not become a contribution from the filer to the giver. Sunshine tells filers not to make these entries, so later years may not have them.
3. **Paid incurred IEs are counted twice (C18).** Map `Incurred Independent Expenditure` like `Incurred Obligation`.
4. **The config misses 2024 values that October lacked (C14, C19)**: 256 receipts with Recall categories and 2 "Staff Exclusive Entity" contributors. Also, ballot events on two lines lose the office for 103 committees (C25).
5. **Comments that are wrong while the mapping is right**: entity id 2 is "Unitemized" (C12); segregated funds belong to parties and LCCs (C20); Sunshine launched in 2025 (C33); registrant/entity id collisions are 109, not 9 (C13).
6. **Still open**: whether the download really shows only the current version after an amendment (C11); `FOR` stance (C24); `Local Office` as `other` (C16).

## 5. Not done

- No row was traced on the website. Section 2 lists the rows to trace.
- `normalize`, `clean` and `link` were not run on the re-downloaded data.
- The S6–S8 quotes come from a research agent and were not re-read. No source has an archived copy.
- Only 2024 was measured. Earlier years (CFIS-era, converted) and 2025–2026 (Sunshine-era) may have other categories, and in-kind offsetting entries may stop.
