DEPARTMENTS = ["Sales", "HR", "IT", "Finance", "Operations", "Marketing", "Manufacturing", "Other"]
WORKFORCE_TRACKS = ["Recruitment", "IT", "Sales", "Operations", "Finance", "HR", "Payroll", "Other"]
JOB_EMPLOYMENT_TYPES = ["FULL_TIME", "PART_TIME", "CONTRACT", "INTERNSHIP"]
WORKPLACE_TYPES = ["ONSITE", "HYBRID", "REMOTE"]
EXPERIENCE_RANGES = ["FRESHER", "0_1", "1_3", "3_5", "5_10", "10_PLUS"]
MAX_NOTICE_PERIODS = ["IMMEDIATE", "UP_TO_15_DAYS", "UP_TO_30_DAYS", "UP_TO_60_DAYS", "ANY"]
WORKING_DAYS_OPTIONS = ["FIVE_DAYS", "SIX_DAYS", "OTHER"]
WORK_SHIFT_OPTIONS = ["DAY", "NIGHT", "ROTATIONAL"]

EXPERIENCE_RANGE_MONTH_BOUNDS: dict[str, tuple[int, int]] = {
    "FRESHER": (0, 6),
    "0_1": (0, 12),
    "1_3": (12, 36),
    "3_5": (36, 60),
    "5_10": (60, 120),
    "10_PLUS": (120, 600),
}

NOTICE_PERIOD_MAX_DAYS: dict[str, int] = {
    "IMMEDIATE": 0,
    "UP_TO_15_DAYS": 15,
    "UP_TO_30_DAYS": 30,
    "UP_TO_60_DAYS": 60,
    "ANY": 365,
}