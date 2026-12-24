"""Money and India-time helpers. Money is ALWAYS integer paise inside the app (Rule 1)."""

from datetime import UTC, date, datetime, time, timedelta, timezone

# India Standard Time has a fixed offset (no daylight saving), so a fixed timezone is exact
# and needs no tz database (Windows Python has none built in).
IST = timezone(timedelta(hours=5, minutes=30), name="IST")


def paise_to_rupees(paise: int) -> str:
    """125050 -> '1250.50', -5 -> '-0.05'. Integer maths only: no float can sneak in."""
    sign = "-" if paise < 0 else ""
    whole, fraction = divmod(abs(paise), 100)
    return f"{sign}{whole}.{fraction:02d}"


def ist_midnight_utc(day: date) -> datetime:
    """The UTC moment when `day` starts in India."""
    return datetime.combine(day, time(0), tzinfo=IST).astimezone(UTC)


def today_ist() -> date:
    return datetime.now(IST).date()
