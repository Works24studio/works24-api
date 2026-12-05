from datetime import datetime, timezone
from typing import Sequence


def calculate_merged_experience_months(experiences: Sequence) -> int:
    """
    Computes total work experience in months from employment dates,
    safely handling year-only entries (month=None) and merging overlapping
    intervals so concurrent roles or internships are counted once.
    """
    if not experiences:
        return 0

    now = datetime.now(timezone.utc)
    current_abs_month = now.year * 12 + now.month

    intervals: list[tuple[int, int]] = []
    for exp in experiences:
        start_year = getattr(exp, "start_year", None) if not isinstance(exp, dict) else exp.get("start_year")
        if not start_year:
            continue

        raw_start_month = (
            getattr(exp, "start_month", None) if not isinstance(exp, dict) else exp.get("start_month")
        )
        start_month = int(raw_start_month) if raw_start_month else 1
        start_abs = int(start_year) * 12 + max(1, min(12, start_month))

        is_current = bool(
            getattr(exp, "is_current", False) if not isinstance(exp, dict) else exp.get("is_current", False)
        )
        end_year = getattr(exp, "end_year", None) if not isinstance(exp, dict) else exp.get("end_year")
        end_month = getattr(exp, "end_month", None) if not isinstance(exp, dict) else exp.get("end_month")

        if is_current or end_year is None:
            end_abs = current_abs_month
        else:
            resolved_end_month = int(end_month) if end_month else 12
            end_abs = int(end_year) * 12 + max(1, min(12, resolved_end_month))

        if end_abs >= start_abs:
            intervals.append((start_abs, end_abs))

    if not intervals:
        return 0

    intervals.sort(key=lambda pair: (pair[0], pair[1]))
    merged: list[list[int]] = [[intervals[0][0], intervals[0][1]]]

    for start, end in intervals[1:]:
        prev = merged[-1]
        if start <= prev[1] + 1:
            prev[1] = max(prev[1], end)
        else:
            merged.append([start, end])

    total_months = sum((end - start + 1) for start, end in merged)
    return max(0, total_months)


def format_tenure_label(total_months: int) -> str:
    if total_months <= 0:
        return "Fresher (0 months)"
    years, months = divmod(total_months, 12)
    parts: list[str] = []
    if years:
        parts.append(f"{years} {'year' if years == 1 else 'years'}")
    if months:
        parts.append(f"{months} {'month' if months == 1 else 'months'}")
    return " and ".join(parts)