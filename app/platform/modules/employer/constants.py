from enum import StrEnum


class HiringAccountType(StrEnum):
    DIRECT_EMPLOYER = "DIRECT_EMPLOYER"
    RECRUITMENT_AGENCY = "RECRUITMENT_AGENCY"


COMPANY_SIZE_OPTIONS = [
    "1–10",
    "11–50",
    "51–200",
    "201–500",
    "501–1,000",
    "1,001+",
]

RECRUITMENT_SERVICE_OPTIONS = [
    "Permanent Hiring",
    "Contract Staffing",
    "Bulk Hiring",
    "Executive Search",
    "Other",
]

INDUSTRY_OPTIONS = [
    "IT & Software",
    "Banking & Financial Services",
    "Manufacturing",
    "Retail & E-commerce",
    "Healthcare",
    "Education",
    "Logistics & Supply Chain",
    "Real Estate & Construction",
    "Hospitality",
    "Consulting & Professional Services",
    "Other",
]