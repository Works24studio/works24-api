from datetime import datetime, timezone
from typing import Sequence


def calculate_merged_experience_months(experiences: Sequence) -> int:
    """
    Computes total work experience in months from saved employment dates,
    merging overlapping intervals so concurrent/overlapping jobs are counted once.
    """
    if not experiences:
        return 0

    now = datetime.now(timezone.utc)
    current_abs_month = now.year * 12 + now.month

    intervals: list[tuple[int, int]] = []
    for exp in experiences:
        start_abs = exp.start_year * 12 + exp.start_month
        if exp.is_current or exp.end_year is None or exp.end_month is None:
            end_abs = current_abs_month
        else:
            end_abs = exp.end_year * 12 + exp.end_month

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

    # Inclusive month span (e.g., Jan 2024 to Jan 2024 = 1 month)
    total_months = sum((end - start + 1) for start, end in merged)
    return max(0, total_months)


def format_tenure_label(total_months: int) -> str:
    if total_months <= 0:
        return "Fresher (0 months)"
    years, months = divmod(total_months, 12)
    parts: list[str] = []
    if years:
        parts.append(f"{years} year{'s' if years != 1 else ''}")
    if months:
        parts.append(f"{months} month{'s' if months != 1 else ''}")
    return " and ".join(parts)