"""Generate synthetic Virginia raw files that mirror the real file layouts.

All names, addresses, ids and amounts are fake. Headers and value formats are
copied from the Department of Elections' bulk export
(https://apps.elections.virginia.gov/SBE_CSV/CF/, 2026-11-30 download):

- ``2024_01/``: the COMET-era monthly layout (2012_03 onward): Report.csv and
  ScheduleA..I.csv. Schedule B and F write dates as ``2023-07-08 00:00:00``,
  the others as ``11/03/2023``. Schedule F, G and H have no form and are not
  written.
- ``1999/``: the legacy "spaced" header layout for candidate files
  (33 columns), PAC files (30 columns) and ScheduleA_PAC.csv (28 columns).
  The real files start with a UTF-8 byte order mark before a quoted header.
- ``2011/``: the legacy upper-case layout of ScheduleA_PAC.csv (33 columns),
  ScheduleD.csv (37) and ScheduleD_PAC.csv (34), with ``NULL`` for missing
  values and ``m/d/yyyy`` dates. The real 2011 ScheduleA_PAC.csv writes dates
  as ``7-Jan``; the fixture does too, so the config's handling of it (null)
  is exercised.

Each file has three rows. One form per file; the golden-row tests in
tests/test_state_golden_rows.py check individual rows.
"""

import csv
from pathlib import Path

COMET_REPORT = [
    "ReportId", "CommitteeCode", "CommitteeName", "CommitteeType", "CandidateName",
    "IsStateWide", "IsGeneralAssembly", "IsLocal", "Party", "FecNumber", "ReportYear",
    "FilingDate", "StartDate", "EndDate", "AddressLine1", "AddressLine2", "AddressLine3",
    "City", "StateCode", "ZipCode", "FilingType", "IsFinalReport", "IsAmendment",
    "AmendmentCount", "SubmitterPhone", "SubmitterEmail", "ElectionCycle",
    "ElectionCycleStartDate", "ElectionCycleEndDate", "OfficeSought", "District",
    "NoActivity", "BalanceLastReportingPeriod", "DateOfReferendum", "SubmittedDate",
    "AccountId", "DueDate", "IsXmlUpload", "ReportUID",
]  # fmt: skip
COMET_SCHEDULE_A = [
    "ReportId", "CommitteeContactId", "FirstName", "MiddleName", "LastOrCompanyName",
    "Prefix", "Suffix", "NameOfEmployer", "OccupationOrTypeOfBusiness",
    "PrimaryCityAndStateOfEmploymentOrBusiness", "AddressLine1", "AddressLine2", "City",
    "StateCode", "ZipCode", "IsIndividual", "TransactionDate", "Amount", "TotalToDate",
    "ScheduleAId", "ScheduleId", "ReportUID",
]  # fmt: skip
COMET_SCHEDULE_B = COMET_SCHEDULE_A[:19] + [
    "ScheduleBId", "ValuationBasis", "ProductOrService", "ScheduleId", "ReportUID",
]  # fmt: skip
COMET_SCHEDULE_C = [
    "ReportId", "CommitteeContactId", "FirstName", "MiddleName", "LastOrCompanyName",
    "Prefix", "Suffix", "AddressLine1", "AddressLine2", "City", "StateCode", "ZipCode",
    "IsIndividual", "TransactionDate", "Amount", "ScheduleCId", "ReceiptType",
    "ScheduleId", "ReportUID",
]  # fmt: skip
COMET_SCHEDULE_D = [
    "ScheduleDId", "ReportId", "CommitteeContactId", "FirstName", "MiddleName",
    "LastOrCompanyName", "Prefix", "Suffix", "AddressLine1", "AddressLine2", "City",
    "StateCode", "ZipCode", "IsIndividual", "TransactionDate", "Amount",
    "AuthorizingName", "ItemOrService", "ScheduleId", "ReportUID",
]  # fmt: skip
COMET_SCHEDULE_E = [
    "ReportId", "TransactionDate", "Amount", "ScheduleEId", "LenderCommitteeContactId",
    "LenderFirstName", "LenderMiddleName", "LenderLastOrCompanyName", "LenderPrefix",
    "LenderSuffix", "LenderAddressLine1", "LenderAddressLine2", "LenderCity",
    "LenderState", "LenderZipCode", "LenderIsIndividual", "CoBorrowerCommitteeContactId",
    "CoBorrowerFirstName", "CoBorrowerMiddleName", "CoBorrowerLastOrCompanyName",
    "CoBorrowerPrefix", "CoBorrowerSuffix", "CoBorrowerAddressLine1",
    "CoBorrowerAddressLine2", "CoBorrowerCity", "CoBorrowerState", "CoBorrowerZipCode",
    "CoBorrowerIsIndividual", "TransactionType", "LoanBalance", "ScheduleId", "ReportUID",
]  # fmt: skip
COMET_SCHEDULE_I = [
    "ReportId", "ScheduleId", "ScheduleIId", "CommitteeContactId", "FirstName",
    "MiddleName", "LastOrCompanyName", "Prefix", "Suffix", "AddressLine1", "AddressLine2",
    "City", "StateCode", "ZipCode", "IsIndividual", "TransactionDate", "Amount",
    "AuthorizingName", "TypeOfDisposition", "ReportUID",
]  # fmt: skip

LEGACY_CANDIDATE = [
    "Committee Code", "Committee Name", "Report Year", "Report Due Date", "Report Code",
    "Report Start Date", "Report Ending Date", "Fling Source Type", "Filing Type",
    "Amended Count", "Date Received", "Filing Status", "Officer Position", "Last Name",
    "First Name", "Middle Name", "Office Code", "Office Sub Code", "Party", "Entity Name",
    "Entity Address", "Entity City", "Entity State", "Entity Zip", "Entity Occupation",
    "Entity Place Of Business", "Trans Type", "Trans Date", "Trans Amount",
    "Trans Agg To Date", "Trans Value Basis", "Trans Service Or Goods", "Entity Employer",
]  # fmt: skip
LEGACY_PAC = [
    c for c in LEGACY_CANDIDATE if c not in ("Office Code", "Office Sub Code", "Party")
]
LEGACY_PAC_A = LEGACY_PAC[:23] + [
    "Entity Employer", "Trans Type", "Trans Date", "Trans Amount", "Trans Agg To Date",
]  # fmt: skip
UPPER_A_PAC = [
    "COMMITTEE_CODE", "COMMITTEE_ID", "COMMITTEE_TYPE_CODE", "COMMITTEE_NAME", "REPORT_YEAR",
    "DATE_RECEIVED", "DATE_ACKNOWLEDGED", "FILING_STATUS", "FILING_TYPE", "ELECTION_YEAR",
    "OFFICER_POSITION", "LASTNAME", "FIRSTNAME", "MIDDLENAME", "SCHED_ID", "ENTITY_NAME",
    "ENTITY_ADDRESS", "ENTITY_CITY", "ENTITY_STATE", "ENTITY_ZIP", "ENTITY_OCCUPATION",
    "ENTITY_PLACE_OF_BUSINESS", "TRANS_TYPE", "TRANS_DATE", "TRANS_AMNT",
    "TRANS_AGG_TO_DATE", "ENTITY_EMPLOYER", "Report_Due_Date", "Report_Code", "REPORT_DATE",
    "REPORT_ENDING_DATE", "Filing_Source_Type", "Amended_Count",
]  # fmt: skip
UPPER_D = [
    "COMMITTEE_CODE", "COMMITTEE_ID", "COMMITTEE_TYPE_CODE", "COMMITTEE_NAME", "REPORT_YEAR",
    "DATE_RECEIVED", "DATE_ACKNOWLEDGED", "FILING_STATUS", "FILING_TYPE", "ELECTION_YEAR",
    "OFFICER_POSITION", "LASTNAME", "FIRSTNAME", "MIDDLENAME", "OFFICE_CODE",
    "OFFICE_SUB_CODE", "Party_Desc", "SCHED_ID", "ENTITY_NAME", "ENTITY_ADDRESS",
    "ENTITY_CITY", "ENTITY_STATE", "ENTITY_ZIP", "ENTITY_OCCUPATION",
    "ENTITY_PLACE_OF_BUSINESS", "TRANS_TYPE", "TRANS_DATE", "TRANS_AMNT", "TRANS_OFFICER",
    "TRANS_ITEM_OR_SERVICE", "Sch_Record_Key", "Report_Due_Date", "Report_Code",
    "REPORT_DATE", "REPORT_ENDING_DATE", "Filing_Source_Type", "Amended_Count",
]  # fmt: skip
UPPER_D_PAC = [
    c for c in UPPER_D if c not in ("OFFICE_CODE", "OFFICE_SUB_CODE", "Party_Desc")
]

UID = "{00000000-0000-0000-0000-0000000000%02d}"

# ---- COMET rows (2024_01) ----

COMET_REPORTS = [
    {
        "ReportId": "900001",
        "CommitteeCode": "CC-20-00001",
        "CommitteeName": "Friends of Jane Testperson",
        "CommitteeType": "Candidate Campaign Committee",
        "CandidateName": "Ms. Jane Q Testperson",
        "IsStateWide": "False",
        "IsGeneralAssembly": "True",
        "IsLocal": "False",
        "Party": "Democratic",
        "ReportYear": "2023",
        "FilingDate": "2024-01-15 10:00:00.000000000",
        "StartDate": "2023-07-01 00:00:00",
        "EndDate": "2023-12-31 00:00:00",
        "AddressLine1": "1 Example St",
        "City": "Richmond",
        "StateCode": "VA",
        "ZipCode": "23219",
        "FilingType": "Report",
        "IsFinalReport": "False",
        "IsAmendment": "False",
        "AmendmentCount": "0",
        "SubmitterPhone": "804-555-0101",
        "SubmitterEmail": "jane@example.com",
        "ElectionCycle": "11/2023",
        "ElectionCycleStartDate": "2020-01-01 00:00:00",
        "ElectionCycleEndDate": "2023-12-31 00:00:00",
        "OfficeSought": "Member House of Delegates",
        "District": "House Of Delegates - 88th District",
        "NoActivity": "False",
        "BalanceLastReportingPeriod": "1000.00",
        "SubmittedDate": "2024-01-15 10:05:00.000000000",
        "AccountId": UID % 1,
        "DueDate": "2024-01-16 23:59:59",
        "IsXmlUpload": "False",
        "ReportUID": UID % 11,
    },
    {
        "ReportId": "900002",
        "CommitteeCode": "PAC-12-00002",
        "CommitteeName": "Example Industry PAC",
        "CommitteeType": "Political Action Committee",
        "Party": "",
        "ReportYear": "2023",
        "FilingDate": "2024-01-10 09:00:00.000000000",
        "StartDate": "2023-07-01 00:00:00",
        "EndDate": "2023-12-31 00:00:00",
        "AddressLine1": "PO Box 2",
        "City": "Alexandria",
        "StateCode": "VA",
        "ZipCode": "22314",
        "FilingType": "Report",
        "IsFinalReport": "False",
        "IsAmendment": "True",
        "AmendmentCount": "1",
        "SubmitterPhone": "",
        "SubmitterEmail": "pac@example.com",
        "ElectionCycle": "",
        "ElectionCycleStartDate": "2023-01-01 00:00:00",
        "ElectionCycleEndDate": "2023-12-31 00:00:00",
        "OfficeSought": "",
        "District": "",
        "NoActivity": "False",
        "BalanceLastReportingPeriod": ".00",
        "SubmittedDate": "2024-01-10 09:05:00.000000000",
        "AccountId": UID % 2,
        "DueDate": "2024-01-16 23:59:59",
        "IsXmlUpload": "True",
        "ReportUID": UID % 12,
    },
    {
        "ReportId": "900003",
        "CommitteeCode": "CC-22-00003",
        "CommitteeName": "Sam Sample for Sheriff",
        "CommitteeType": "Candidate Campaign Committee",
        "CandidateName": "Sam Sample",
        "IsStateWide": "False",
        "IsGeneralAssembly": "False",
        "IsLocal": "True",
        "Party": "Independent",
        "ReportYear": "2024",
        "FilingDate": "2024-01-20 12:00:00.000000000",
        "StartDate": "2024-01-01 00:00:00",
        "EndDate": "2024-01-15 00:00:00",
        "AddressLine1": "3 Sample Rd",
        "City": "Norfolk",
        "StateCode": "VA",
        "ZipCode": "23510",
        "FilingType": "Large Contribution Report",
        "IsFinalReport": "False",
        "IsAmendment": "False",
        "AmendmentCount": "0",
        "SubmitterPhone": "(757) 555-0103",
        "SubmitterEmail": "sam@example.com",
        "ElectionCycle": "11/2027",
        "ElectionCycleStartDate": "2024-01-01 00:00:00",
        "ElectionCycleEndDate": "2027-12-31 00:00:00",
        "OfficeSought": "Sheriff",
        "District": "",
        "NoActivity": "False",
        "BalanceLastReportingPeriod": "",
        "SubmittedDate": "2024-01-20 12:05:00.000000000",
        "AccountId": UID % 3,
        "DueDate": "2024-01-22 23:59:59",
        "IsXmlUpload": "False",
        "ReportUID": UID % 13,
    },
]

COMET_SCHEDULE_A_ROWS = [
    {
        "ReportId": "900001",
        "CommitteeContactId": "5001",
        "FirstName": "Alex",
        "MiddleName": "B",
        "LastOrCompanyName": "Donor",
        "Prefix": "Mr.",
        "Suffix": "",
        "NameOfEmployer": "Example School",
        "OccupationOrTypeOfBusiness": "Teacher",
        "PrimaryCityAndStateOfEmploymentOrBusiness": "Richmond VA",
        "AddressLine1": "10 Giver Ln",
        "AddressLine2": "",
        "City": "Richmond",
        "StateCode": "VA",
        "ZipCode": "23220",
        "IsIndividual": "True",
        "TransactionDate": "11/03/2023",
        "Amount": "300.00",
        "TotalToDate": "300.00",
        "ScheduleAId": "7000001",
        "ScheduleId": "",
        "ReportUID": UID % 11,
    },
    {
        "ReportId": "900001",
        "CommitteeContactId": "",
        "FirstName": "",
        "MiddleName": "",
        "LastOrCompanyName": "Example Industry PAC",
        "Prefix": "",
        "Suffix": "",
        "NameOfEmployer": "",
        "OccupationOrTypeOfBusiness": "Political Action Committee",
        "PrimaryCityAndStateOfEmploymentOrBusiness": "Alexandria VA",
        "AddressLine1": "PO Box 2",
        "AddressLine2": "",
        "City": "Alexandria",
        "StateCode": "VA",
        "ZipCode": "22314",
        "IsIndividual": "False",
        "TransactionDate": "12/22/2023",
        "Amount": "20000.00",
        "TotalToDate": "25000.00",
        "ScheduleAId": "7000002",
        "ScheduleId": "",
        "ReportUID": UID % 11,
    },
    {
        "ReportId": "900003",
        "CommitteeContactId": "5003",
        "FirstName": "Casey",
        "MiddleName": "",
        "LastOrCompanyName": "Giver",
        "Prefix": "",
        "Suffix": "Jr.",
        "NameOfEmployer": "Retired",
        "OccupationOrTypeOfBusiness": "Retired",
        "PrimaryCityAndStateOfEmploymentOrBusiness": "Norfolk",
        "AddressLine1": "12 Harbor St",
        "AddressLine2": "Apt 2",
        "City": "Norfolk",
        "StateCode": "VA",
        "ZipCode": "23510",
        "IsIndividual": "True",
        "TransactionDate": "01/09/2024",
        "Amount": ".05",
        "TotalToDate": "100.05",
        "ScheduleAId": "7000003",
        "ScheduleId": "",
        "ReportUID": UID % 13,
    },
]

COMET_SCHEDULE_B_ROWS = [
    {
        **{
            k: v
            for k, v in COMET_SCHEDULE_A_ROWS[0].items()
            if k not in ("ScheduleAId",)
        },
        "TransactionDate": "2023-07-08 00:00:00",
        "Amount": "325.00",
        "TotalToDate": "625.00",
        "ScheduleBId": "7100001",
        "ValuationBasis": "Fair Market Value",
        "ProductOrService": "t shirt printing",
    },
    {
        "ReportId": "900002",
        "CommitteeContactId": "5004",
        "FirstName": "",
        "MiddleName": "",
        "LastOrCompanyName": "Example Caterers LLC",
        "Prefix": "",
        "Suffix": "",
        "NameOfEmployer": "",
        "OccupationOrTypeOfBusiness": "Catering",
        "PrimaryCityAndStateOfEmploymentOrBusiness": "Arlington, VA",
        "AddressLine1": "77 Food Ct",
        "AddressLine2": "",
        "City": "Arlington",
        "StateCode": "VA",
        "ZipCode": "22201",
        "IsIndividual": "False",
        "TransactionDate": "2023-10-01 00:00:00",
        "Amount": "1200.00",
        "TotalToDate": "1200.00",
        "ScheduleBId": "7100002",
        "ValuationBasis": "ActualCost",
        "ProductOrService": "Reception food",
        "ScheduleId": "",
        "ReportUID": UID % 12,
    },
    {
        **{
            k: v
            for k, v in COMET_SCHEDULE_A_ROWS[2].items()
            if k not in ("ScheduleAId",)
        },
        "TransactionDate": "2024-01-02 00:00:00",
        "Amount": "50.00",
        "TotalToDate": "150.05",
        "ScheduleBId": "7100003",
        "ValuationBasis": "Actual Cost",
        "ProductOrService": "yard signs",
    },
]

COMET_SCHEDULE_C_ROWS = [
    {
        "ReportId": "900001",
        "CommitteeContactId": "5005",
        "FirstName": "",
        "MiddleName": "",
        "LastOrCompanyName": "Example Credit Union",
        "Prefix": "",
        "Suffix": "",
        "AddressLine1": "PO Box 9",
        "AddressLine2": "",
        "City": "Waynesboro",
        "StateCode": "VA",
        "ZipCode": "22980",
        "IsIndividual": "False",
        "TransactionDate": "12/31/2023",
        "Amount": "1.25",
        "ScheduleCId": "7200001",
        "ReceiptType": "Interest",
        "ScheduleId": "",
        "ReportUID": UID % 11,
    },
    {
        "ReportId": "900002",
        "CommitteeContactId": "5006",
        "FirstName": "",
        "MiddleName": "",
        "LastOrCompanyName": "Example Print Shop",
        "Prefix": "",
        "Suffix": "",
        "AddressLine1": "5 Ink Way",
        "AddressLine2": "",
        "City": "Richmond",
        "StateCode": "VA",
        "ZipCode": "23219",
        "IsIndividual": "False",
        "TransactionDate": "11/20/2023",
        "Amount": "75.00",
        "ScheduleCId": "7200002",
        "ReceiptType": "Refund",
        "ScheduleId": "",
        "ReportUID": UID % 12,
    },
    {
        "ReportId": "900003",
        "CommitteeContactId": "5007",
        "FirstName": "Pat",
        "MiddleName": "",
        "LastOrCompanyName": "Vendor",
        "Prefix": "",
        "Suffix": "",
        "AddressLine1": "8 Main St",
        "AddressLine2": "",
        "City": "Norfolk",
        "StateCode": "VA",
        "ZipCode": "23510",
        "IsIndividual": "True",
        "TransactionDate": "01/05/2024",
        "Amount": "20.00",
        "ScheduleCId": "7200003",
        "ReceiptType": "returned deposit",
        "ScheduleId": "",
        "ReportUID": UID % 13,
    },
]

COMET_SCHEDULE_D_ROWS = [
    {
        "ScheduleDId": "7300001",
        "ReportId": "900001",
        "CommitteeContactId": "5006",
        "FirstName": "",
        "MiddleName": "",
        "LastOrCompanyName": "Example Print Shop",
        "Prefix": "",
        "Suffix": "",
        "AddressLine1": "5 Ink Way",
        "AddressLine2": "",
        "City": "Richmond",
        "StateCode": "VA",
        "ZipCode": "23219",
        "IsIndividual": "False",
        "TransactionDate": "07/23/2023",
        "Amount": "640.00",
        "AuthorizingName": "Jane Testperson",
        "ItemOrService": "Palm cards",
        "ScheduleId": "",
        "ReportUID": UID % 11,
    },
    {
        "ScheduleDId": "7300002",
        "ReportId": "900002",
        "CommitteeContactId": "5008",
        "FirstName": "Dana",
        "MiddleName": "",
        "LastOrCompanyName": "Staffer",
        "Prefix": "",
        "Suffix": "",
        "AddressLine1": "9 Work St",
        "AddressLine2": "",
        "City": "Alexandria",
        "StateCode": "VA",
        "ZipCode": "22314",
        "IsIndividual": "True",
        "TransactionDate": "09/30/2023",
        "Amount": "2500.00",
        "AuthorizingName": "PAC Treasurer",
        "ItemOrService": "Consulting",
        "ScheduleId": "",
        "ReportUID": UID % 12,
    },
    {
        "ScheduleDId": "7300003",
        "ReportId": "900003",
        "CommitteeContactId": "5009",
        "FirstName": "",
        "MiddleName": "",
        "LastOrCompanyName": "Example Diner",
        "Prefix": "",
        "Suffix": "",
        "AddressLine1": "1 Pie Pl",
        "AddressLine2": "",
        "City": "Norfolk",
        "StateCode": "VA",
        "ZipCode": "23510",
        "IsIndividual": "False",
        "TransactionDate": "01/10/2024",
        "Amount": "12.50",
        "AuthorizingName": "Sam Sample",
        "ItemOrService": "Meals",
        "ScheduleId": "",
        "ReportUID": UID % 13,
    },
]

COMET_SCHEDULE_E_ROWS = [
    {
        "ReportId": "900001",
        "TransactionDate": "08/01/2023",
        "Amount": "5000.00",
        "ScheduleEId": "7400001",
        "LenderCommitteeContactId": "5010",
        "LenderFirstName": "Jane",
        "LenderMiddleName": "Q",
        "LenderLastOrCompanyName": "Testperson",
        "LenderPrefix": "",
        "LenderSuffix": "",
        "LenderAddressLine1": "1 Example St",
        "LenderAddressLine2": "",
        "LenderCity": "Richmond",
        "LenderState": "VA",
        "LenderZipCode": "23219",
        "LenderIsIndividual": "True",
        "CoBorrowerIsIndividual": "False",
        "TransactionType": "R",
        "LoanBalance": "5000.00",
        "ScheduleId": "",
        "ReportUID": UID % 11,
    },
    {
        "ReportId": "900001",
        "TransactionDate": "12/15/2023",
        "Amount": "1000.00",
        "ScheduleEId": "7400002",
        "LenderCommitteeContactId": "5010",
        "LenderFirstName": "Jane",
        "LenderMiddleName": "Q",
        "LenderLastOrCompanyName": "Testperson",
        "LenderPrefix": "",
        "LenderSuffix": "",
        "LenderAddressLine1": "1 Example St",
        "LenderAddressLine2": "",
        "LenderCity": "Richmond",
        "LenderState": "VA",
        "LenderZipCode": "23219",
        "LenderIsIndividual": "True",
        "CoBorrowerIsIndividual": "False",
        "TransactionType": "P",
        "LoanBalance": "4000.00",
        "ScheduleId": "",
        "ReportUID": UID % 11,
    },
    {
        "ReportId": "900002",
        "TransactionDate": "10/10/2023",
        "Amount": "15000.00",
        "ScheduleEId": "7400003",
        "LenderCommitteeContactId": "5011",
        "LenderFirstName": "",
        "LenderMiddleName": "",
        "LenderLastOrCompanyName": "Example Bank",
        "LenderPrefix": "",
        "LenderSuffix": "",
        "LenderAddressLine1": "100 Vault Ave",
        "LenderAddressLine2": "",
        "LenderCity": "Richmond",
        "LenderState": "VA",
        "LenderZipCode": "23219",
        "LenderIsIndividual": "False",
        "CoBorrowerIsIndividual": "False",
        "TransactionType": "R",
        "LoanBalance": "15000.00",
        "ScheduleId": "",
        "ReportUID": UID % 12,
    },
]

COMET_SCHEDULE_I_ROWS = [
    {
        "ReportId": "900003",
        "ScheduleId": "",
        "ScheduleIId": "7500001",
        "CommitteeContactId": "5012",
        "FirstName": "",
        "MiddleName": "",
        "LastOrCompanyName": "Example Food Bank",
        "Prefix": "",
        "Suffix": "",
        "AddressLine1": "2 Charity Way",
        "AddressLine2": "",
        "City": "Norfolk",
        "StateCode": "VA",
        "ZipCode": "23510",
        "IsIndividual": "False",
        "TransactionDate": "01/12/2024",
        "Amount": "809.50",
        "AuthorizingName": "Sam Sample",
        "TypeOfDisposition": "surplus funds donated",
        "ReportUID": UID % 13,
    },
    {
        "ReportId": "900003",
        "ScheduleId": "",
        "ScheduleIId": "7500002",
        "CommitteeContactId": "5003",
        "FirstName": "Casey",
        "MiddleName": "",
        "LastOrCompanyName": "Giver",
        "Prefix": "",
        "Suffix": "Jr.",
        "AddressLine1": "12 Harbor St",
        "AddressLine2": "Apt 2",
        "City": "Norfolk",
        "StateCode": "VA",
        "ZipCode": "23510",
        "IsIndividual": "True",
        "TransactionDate": "01/13/2024",
        "Amount": "7.41",
        "AuthorizingName": "Sam Sample",
        "TypeOfDisposition": "surplus funds to a contributor",
        "ReportUID": UID % 13,
    },
    {
        "ReportId": "900001",
        "ScheduleId": "",
        "ScheduleIId": "7500003",
        "CommitteeContactId": "5013",
        "FirstName": "",
        "MiddleName": "",
        "LastOrCompanyName": "Friends of Jane Testperson (2027)",
        "Prefix": "",
        "Suffix": "",
        "AddressLine1": "1 Example St",
        "AddressLine2": "",
        "City": "Richmond",
        "StateCode": "VA",
        "ZipCode": "23219",
        "IsIndividual": "False",
        "TransactionDate": "12/27/2023",
        "Amount": "150.00",
        "AuthorizingName": "Jane Testperson",
        "TypeOfDisposition": "Balance payout to new committee",
        "ReportUID": UID % 11,
    },
]

# ---- legacy spaced rows (1999) ----

CANDIDATE = {
    "Committee Code": "CC980001",
    "Committee Name": "Friends of Vance Testperson",
    "Report Year": "1999",
    "Report Due Date": "07/15/1999",
    "Report Code": "JULN15_99",
    "Report Start Date": "05/27/1999",
    "Report Ending Date": "06/30/1999",
    "Fling Source Type": "E",
    "Filing Type": "R",
    "Amended Count": "",
    "Date Received": "07/20/1999",
    "Filing Status": "T",
    "Officer Position": "CandOfficer",
    "Last Name": "Testperson",
    "First Name": "Vance",
    "Middle Name": "S.",
    "Office Code": "HOD",
    "Office Sub Code": "024",
    "Party": "Virginia Republican Party",
}
PAC = {
    "Committee Code": "91-001",
    "Committee Name": "Example Insurance Agents PAC",
    "Report Year": "1999",
    "Report Due Date": "04/15/1999",
    "Report Code": "APRN15_99",
    "Report Start Date": "01/01/1999",
    "Report Ending Date": "03/01/1999",
    "Fling Source Type": "D",
    "Filing Type": "A",
    "Amended Count": "",
    "Date Received": "08/24/2000",
    "Filing Status": "T",
    "Officer Position": "Treasurer",
    "Last Name": "Keeper",
    "First Name": "Robert",
    "Middle Name": "N",
}


def legacy_rows(filer: dict, kind: str) -> list[dict]:
    """Three rows for a legacy schedule: kind is the schedule letter"""
    entities = [
        {"Entity Name": "Harris Steve", "Entity Address": "P. O. Box 579", "Entity City": "Powhatan",
         "Entity State": "VA", "Entity Zip": "23139", "Entity Occupation": "Ins.",
         "Entity Place Of Business": "Powhatan", "Entity Employer": "Example Agency"},
        {"Entity Name": "Example Resort", "Entity Address": "PO Box 706", "Entity City": "Nellysford",
         "Entity State": "VA", "Entity Zip": "22958", "Entity Occupation": "Resort",
         "Entity Place Of Business": "Va", "Entity Employer": ""},
        {"Entity Name": "Postmaster General", "Entity Address": "Amherst Post Office",
         "Entity City": "Amherst", "Entity State": "VA", "Entity Zip": "24521", "Entity Occupation": "",
         "Entity Place Of Business": "", "Entity Employer": ""},
    ]  # fmt: skip
    transactions = {
        "A": [
            ("R", "01/04/1999", "250.00"),
            ("R", "01/07/1999", "200.00"),
            ("R", "02/01/1999", "1000.00"),
        ],
        "B": [
            ("R", "06/28/1999", "480.00"),
            ("R", "07/21/1999", "176.15"),
            ("R", "08/02/1999", "35.00"),
        ],
        "C": [
            ("R", "11/09/1999", "91.36"),
            ("R", "07/31/1999", "800.00"),
            ("R", "08/15/1999", "2.50"),
        ],
        "D": [
            ("P", "06/03/1999", "200.00"),
            ("P", "06/08/1999", "330.00"),
            ("R", "06/09/1999", "15.00"),
        ],
        "E": [
            ("R", "12/31/1999", "800.00"),
            ("P", "12/31/1999", "904.33"),
            ("R", "10/01/1999", "250.00"),
        ],
        "I": [
            ("P", "06/23/1999", "31073.03"),
            ("P", "12/31/1999", "54133.89"),
            ("P", "12/30/1999", "10.00"),
        ],
    }
    rows = []
    for entity, (trans_type, date, amount) in zip(
        entities, transactions[kind], strict=True
    ):
        row = {
            **filer, **entity, "Trans Type": trans_type, "Trans Date": date, "Trans Amount": amount,
            "Trans Agg To Date": amount if kind in "AB" else "",
            "Trans Value Basis": "Fair Market Value" if kind == "B" else "",
            "Trans Service Or Goods": {"B": "Resort passes", "D": "Postage"}.get(kind, ""),
        }  # fmt: skip
        rows.append(row)
    return rows


# ---- legacy upper-case rows (2011) ----

UPPER_PAC = {
    "COMMITTEE_CODE": "91-107",
    "COMMITTEE_ID": "910107",
    "COMMITTEE_TYPE_CODE": "2",
    "COMMITTEE_NAME": "Example Society PAC",
    "REPORT_YEAR": "2011",
    "DATE_RECEIVED": "7-Apr",
    "DATE_ACKNOWLEDGED": "7-Apr",
    "FILING_STATUS": "T",
    "FILING_TYPE": "R",
    "ELECTION_YEAR": "0",
    "OFFICER_POSITION": "Treasurer",
    "LASTNAME": "Keeper",
    "FIRSTNAME": "William",
    "MIDDLENAME": "",
    "Report_Due_Date": "15-Apr",
    "Report_Code": "PAC2110001",
    "REPORT_DATE": "1-Jan",
    "REPORT_ENDING_DATE": "31-Mar",
    "Filing_Source_Type": "E",
    "Amended_Count": "0",
}
UPPER_CANDIDATE = {
    "COMMITTEE_CODE": "CC980555",
    "COMMITTEE_ID": "980555",
    "COMMITTEE_TYPE_CODE": "1",
    "COMMITTEE_NAME": "Reynolds for State Senate",
    "REPORT_YEAR": "2011",
    "DATE_RECEIVED": "4/6/2011",
    "DATE_ACKNOWLEDGED": "4/6/2011",
    "FILING_STATUS": "T",
    "FILING_TYPE": "R",
    "ELECTION_YEAR": "2011",
    "OFFICER_POSITION": "CandOfficer",
    "LASTNAME": "Reynolds",
    "FIRSTNAME": "William",
    "MIDDLENAME": "Roscoe",
    "OFFICE_CODE": "SEN",
    "OFFICE_SUB_CODE": "20",
    "Party_Desc": "Virginia Democratic Party",
    "Report_Due_Date": "Apr 15 2011 12:00AM",
    "Report_Code": "CC20110003",
    "REPORT_DATE": "1/1/2011",
    "REPORT_ENDING_DATE": "3/31/2011",
    "Filing_Source_Type": "E",
    "Amended_Count": "0",
}
UPPER_PAC_2011 = {**UPPER_PAC, "COMMITTEE_CODE": "91-200", "COMMITTEE_ID": "910200",
                  "COMMITTEE_TYPE_CODE": "3", "COMMITTEE_NAME": "Example County Democratic Committee",
                  "DATE_RECEIVED": "4/7/2011", "DATE_ACKNOWLEDGED": "4/7/2011",
                  "Report_Due_Date": "Apr 15 2011 12:00AM", "REPORT_DATE": "1/1/2011",
                  "REPORT_ENDING_DATE": "3/31/2011"}  # fmt: skip

UPPER_A_PAC_ROWS = [
    {**UPPER_PAC, "SCHED_ID": "A", "ENTITY_NAME": "Reavis Ted", "ENTITY_ADDRESS": "388 Colonial Road",
     "ENTITY_CITY": "Fancy Gap", "ENTITY_STATE": "VA", "ENTITY_ZIP": "24328", "ENTITY_OCCUPATION": "Retired",
     "ENTITY_PLACE_OF_BUSINESS": "xxx", "TRANS_TYPE": "R", "TRANS_DATE": "7-Jan", "TRANS_AMNT": "250",
     "TRANS_AGG_TO_DATE": "750", "ENTITY_EMPLOYER": "Retired"},
    {**UPPER_PAC, "SCHED_ID": "A", "ENTITY_NAME": "Example Holdings LLC", "ENTITY_ADDRESS": "1 Corporate Dr",
     "ENTITY_CITY": "Richmond", "ENTITY_STATE": "VA", "ENTITY_ZIP": "23219", "ENTITY_OCCUPATION": "NULL",
     "ENTITY_PLACE_OF_BUSINESS": "NULL", "TRANS_TYPE": "R", "TRANS_DATE": "3/15/2011", "TRANS_AMNT": "5000",
     "TRANS_AGG_TO_DATE": "5000", "ENTITY_EMPLOYER": "NULL"},
    {**UPPER_PAC, "SCHED_ID": "A", "ENTITY_NAME": "Schulz Thomas", "ENTITY_ADDRESS": "9 Refund Rd",
     "ENTITY_CITY": "Roanoke", "ENTITY_STATE": "VA", "ENTITY_ZIP": "24011", "ENTITY_OCCUPATION": "Agent",
     "ENTITY_PLACE_OF_BUSINESS": "Roanoke", "TRANS_TYPE": "R", "TRANS_DATE": "10-Aug", "TRANS_AMNT": "-20",
     "TRANS_AGG_TO_DATE": "0", "ENTITY_EMPLOYER": "Example Insurance"},
]  # fmt: skip

UPPER_D_ROWS = [
    {**UPPER_CANDIDATE, "SCHED_ID": "D", "ENTITY_NAME": "Simply the Best Flowers", "ENTITY_ADDRESS": "51 W. Main St.",
     "ENTITY_CITY": "Martinsville", "ENTITY_STATE": "VA", "ENTITY_ZIP": "24112", "ENTITY_OCCUPATION": "NULL",
     "ENTITY_PLACE_OF_BUSINESS": "NULL", "TRANS_TYPE": "P", "TRANS_DATE": "1/3/2011", "TRANS_AMNT": "45",
     "TRANS_OFFICER": "Wm. Roscoe Reynolds", "TRANS_ITEM_OR_SERVICE": "Gift flowers", "Sch_Record_Key": "661117"},
    {**UPPER_CANDIDATE, "SCHED_ID": "D", "ENTITY_NAME": "Automated Mailing Sys.", "ENTITY_ADDRESS": "P.O. Box 12246",
     "ENTITY_CITY": "Roanoke", "ENTITY_STATE": "VA", "ENTITY_ZIP": "24024", "ENTITY_OCCUPATION": "NULL",
     "ENTITY_PLACE_OF_BUSINESS": "NULL", "TRANS_TYPE": "P", "TRANS_DATE": "1/14/2011", "TRANS_AMNT": "1300.97",
     "TRANS_OFFICER": "Wm. Roscoe Reynolds", "TRANS_ITEM_OR_SERVICE": "Christmas card mailing", "Sch_Record_Key": "661118"},
    {**UPPER_CANDIDATE, "SCHED_ID": "D", "ENTITY_NAME": "Walgreens", "ENTITY_ADDRESS": "2 Drug St",
     "ENTITY_CITY": "Martinsville", "ENTITY_STATE": "VA", "ENTITY_ZIP": "24112", "ENTITY_OCCUPATION": "NULL",
     "ENTITY_PLACE_OF_BUSINESS": "NULL", "TRANS_TYPE": "R", "TRANS_DATE": "02/20/2011", "TRANS_AMNT": "3.14",
     "TRANS_OFFICER": "Wm. Roscoe Reynolds", "TRANS_ITEM_OR_SERVICE": "", "Sch_Record_Key": "661119"},
]  # fmt: skip

UPPER_D_PAC_ROWS = [
    {**UPPER_PAC_2011, "SCHED_ID": "D", "ENTITY_NAME": "Click and Pledge", "ENTITY_ADDRESS": "2200 Kraft Drive Suite 1175",
     "ENTITY_CITY": "Blacksburg", "ENTITY_STATE": "VA", "ENTITY_ZIP": "24060", "ENTITY_OCCUPATION": "NULL",
     "ENTITY_PLACE_OF_BUSINESS": "NULL", "TRANS_TYPE": "P", "TRANS_DATE": "1/1/2011", "TRANS_AMNT": "95.09",
     "TRANS_OFFICER": "Holly  Smith", "TRANS_ITEM_OR_SERVICE": "Credit card transaction/issuance fees",
     "Sch_Record_Key": "661352"},
    {**UPPER_PAC_2011, "SCHED_ID": "D", "ENTITY_NAME": "Copas IT LLC", "ENTITY_ADDRESS": "3654 Beech Down Drive",
     "ENTITY_CITY": "Chantilly", "ENTITY_STATE": "VA", "ENTITY_ZIP": "20151", "ENTITY_OCCUPATION": "NULL",
     "ENTITY_PLACE_OF_BUSINESS": "NULL", "TRANS_TYPE": "P", "TRANS_DATE": "1/17/2011", "TRANS_AMNT": "12",
     "TRANS_OFFICER": "Holly Smith", "TRANS_ITEM_OR_SERVICE": "Website hosting for January",
     "Sch_Record_Key": "661353"},
    {**UPPER_PAC_2011, "SCHED_ID": "D", "ENTITY_NAME": "Friends of Vance Testperson", "ENTITY_ADDRESS": "PO Box 1",
     "ENTITY_CITY": "Amherst", "ENTITY_STATE": "VA", "ENTITY_ZIP": "24521", "ENTITY_OCCUPATION": "NULL",
     "ENTITY_PLACE_OF_BUSINESS": "NULL", "TRANS_TYPE": "P", "TRANS_DATE": "3/30/2011", "TRANS_AMNT": "2500",
     "TRANS_OFFICER": "Holly Smith", "TRANS_ITEM_OR_SERVICE": "Contribution",
     "Sch_Record_Key": "661353"},
]  # fmt: skip


def write(path: Path, header: list[str], rows: list[dict], bom: bool = False) -> None:
    """Write rows under header; columns a row lacks are blank

    The real files quote every field and end lines with CRLF (git stores the
    fixtures with LF, so they are written with LF); the legacy
    spaced files also start with a UTF-8 byte order mark.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig" if bom else "cp1252") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=header,
            quoting=csv.QUOTE_ALL,
            lineterminator="\n",
            extrasaction="raise",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in header})


def write_fixtures(root: Path) -> None:
    """Write one file per form under root/va"""
    state = root / "va"
    comet = state / "2024_01"
    write(comet / "Report.csv", COMET_REPORT, COMET_REPORTS)
    write(comet / "ScheduleA.csv", COMET_SCHEDULE_A, COMET_SCHEDULE_A_ROWS)
    write(comet / "ScheduleB.csv", COMET_SCHEDULE_B, COMET_SCHEDULE_B_ROWS)
    write(comet / "ScheduleC.csv", COMET_SCHEDULE_C, COMET_SCHEDULE_C_ROWS)
    write(comet / "ScheduleD.csv", COMET_SCHEDULE_D, COMET_SCHEDULE_D_ROWS)
    write(comet / "ScheduleE.csv", COMET_SCHEDULE_E, COMET_SCHEDULE_E_ROWS)
    write(comet / "ScheduleI.csv", COMET_SCHEDULE_I, COMET_SCHEDULE_I_ROWS)

    legacy = state / "1999"
    for kind in "BCDEI":
        write(
            legacy / f"Schedule{kind}.csv",
            LEGACY_CANDIDATE,
            legacy_rows(CANDIDATE, kind),
            bom=True,
        )
        write(
            legacy / f"Schedule{kind}_PAC.csv",
            LEGACY_PAC,
            legacy_rows(PAC, kind),
            bom=True,
        )
    write(legacy / "ScheduleA_PAC.csv", LEGACY_PAC_A, legacy_rows(PAC, "A"), bom=True)

    upper = state / "2011"
    write(upper / "ScheduleA_PAC.csv", UPPER_A_PAC, UPPER_A_PAC_ROWS)
    write(upper / "ScheduleD.csv", UPPER_D, UPPER_D_ROWS)
    write(upper / "ScheduleD_PAC.csv", UPPER_D_PAC, UPPER_D_PAC_ROWS)


if __name__ == "__main__":
    write_fixtures(Path(__file__).parent / "raw")
