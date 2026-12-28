from datetime import datetime, time, timedelta, timezone

RESTRICTED_ZONES = {'Main Gate'}
NIGHT_START = time(22)
NIGHT_END = time(6)
MAX_GAP_SECONDS = 20
LOITER_SECONDS = 30
LOW_BATTERY = 20
RECOVERED_BATTERY = 25
VEHICLES = {'vehicle', 'car', 'truck'}

# The fictional property uses a fixed civil offset, including on Windows without a timezone database.
PROPERTY_TIMES = {
    'Asia/Kolkata': timezone(timedelta(hours=5, minutes=30)),
    'UTC': timezone.utc,
}


def after_hours(instant: datetime, property_timezone: str) -> bool:
    local = instant.astimezone(PROPERTY_TIMES[property_timezone]).time()
    return local >= NIGHT_START or local < NIGHT_END
