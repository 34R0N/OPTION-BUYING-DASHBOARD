"""IST time, NSE session hours and the F&O holiday calendar."""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
OPEN, CLOSE = time(9, 15), time(15, 30)

# Weekday holidays, NSE circular FAOP78112. Add each new year when NSE publishes it.
HOLIDAYS = {
    date(2027, 1, 26): "Republic Day", date(2027, 3, 10): "Id-Ul-Fitr", date(2027, 3, 22): "Holi",
    date(2027, 3, 26): "Good Friday", date(2027, 4, 14): "Dr. Ambedkar Jayanti",
    date(2027, 4, 15): "Shri Ram Navami", date(2027, 4, 19): "Mahavir Jayanti",
    date(2027, 5, 17): "Bakri Id", date(2027, 6, 16): "Muharram", date(2027, 10, 29): "Diwali Laxmi Pujan",
}
CALENDAR_THROUGH = date(2027, 12, 31)


def now() -> datetime:
    return datetime.now(IST)


def iso(dt: datetime | None = None) -> str:
    return (dt or now()).astimezone(IST).isoformat(timespec="milliseconds")


def today() -> str:
    return now().date().isoformat()


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in HOLIDAYS


def session(dt: datetime | None = None) -> dict:
    dt = dt or now()
    d, t = dt.date(), dt.time()
    if d in HOLIDAYS:
        state, label = "CLOSED", f"Holiday: {HOLIDAYS[d]}"
    elif d.weekday() >= 5:
        state, label = "CLOSED", "Weekend"
    elif t < time(9, 0):
        state, label = "CLOSED", "Opens 09:15 IST"
    elif t < OPEN:
        state, label = "PRE_OPEN", "Pre-open"
    elif t < CLOSE:
        state, label = "OPEN", "Market open"
    else:
        state, label = "CLOSED", "Closed for the day"
    return {"state": state, "label": label, "calendar_ok": d <= CALENDAR_THROUGH}


def weekly_expiries(n: int = 4, start: date | None = None) -> list[str]:
    """NIFTY weeklies expire on Tuesday, or the previous trading day when Tuesday is a holiday."""
    base = now()
    d = start or base.date()
    out: list[str] = []
    tue = d + timedelta(days=(1 - d.weekday()) % 7)
    while len(out) < n:
        e = tue
        while not is_trading_day(e):
            e -= timedelta(days=1)
        if e > d or (e == d and (start is not None or base.time() < CLOSE)):
            out.append(e.isoformat())
        tue += timedelta(days=7)
    return out


def years_to_expiry(expiry: str, dt: datetime | None = None) -> float:
    dt = dt or now()
    end = datetime.combine(date.fromisoformat(expiry), CLOSE, IST)
    return max((end - dt).total_seconds(), 60) / (365 * 86400)
