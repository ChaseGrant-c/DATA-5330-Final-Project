"""
silver_utils.py
Functions used only by the Silver layer (NWS station observations).

Silver turns the raw NWS GeoJSON lines that Bronze saved into one clean,
typed table with exactly one row per station per observation time.
"""

import re
from datetime import datetime, timezone

import pandas as pd

import config
import utils

log = utils.get_logger("silver")

# The key that makes an observation unique. NWS has no record id that is
# stable across pulls, but a station only reports once per timestamp.
KEY = ["station_id", "obs_ts"]

# Final column order. Every Silver file gets exactly these columns in this
# order, so Gold can glob-read many partitions without schema surprises.
SILVER_COLUMNS = [
    # identity and time
    "station_id", "station_name", "obs_id", "obs_ts", "obs_date", "obs_hr",
    "obs_ts_local", "local_date", "local_hr", "local_dow", "shift", "shift_date",
    # location
    "latitude", "longitude", "elevation_m",
    # measurements (metric, as NWS sends them)
    "temp_c", "dewpoint_c", "rel_humidity_pct", "wind_chill_c", "heat_index_c",
    "wind_dir_deg", "wind_speed_kmh", "wind_gust_kmh",
    "pressure_hpa", "sea_level_pressure_hpa", "visibility_m",
    "precip_1h_mm", "precip_3h_mm", "precip_6h_mm",
    "max_temp_24h_c", "min_temp_24h_c",
    "cloud_cover", "ceiling_m",
    # same measurements in US units for the dashboard
    "temp_f", "wind_speed_mph", "wind_gust_mph", "visibility_mi",
    # weather description and flags
    "text_description", "present_weather", "weather_category",
    "is_fog", "is_rain", "is_snow", "is_low_visibility", "has_gust",
    # lineage
    "raw_message", "load_ts",
]

NUMERIC_COLUMNS = [
    "latitude", "longitude", "elevation_m", "temp_c", "dewpoint_c", "rel_humidity_pct",
    "wind_chill_c", "heat_index_c", "wind_dir_deg", "wind_speed_kmh", "wind_gust_kmh",
    "pressure_hpa", "sea_level_pressure_hpa", "visibility_m", "precip_1h_mm",
    "precip_3h_mm", "precip_6h_mm", "max_temp_24h_c", "min_temp_24h_c", "ceiling_m",
]

# Cloud amounts from least to most covered. Used to pick the "worst" layer.
CLOUD_ORDER = ["CLR", "SKC", "FEW", "SCT", "BKN", "OVC", "VV"]


# ---------- Step 1: watermark ----------
def get_watermark(fs):
    """Find out how far Silver got last time: the newest Bronze load_ts it
    already processed. If the watermark file doesn't exist yet (very first
    run) we start from the year 2000 so every Bronze file gets picked up."""
    watermark = utils.read_watermark(fs, config.SILVER_WATERMARK)
    if watermark is None:
        watermark = datetime(2000, 1, 1, tzinfo=timezone.utc)
        log.info("No Silver watermark yet, processing all of Bronze.")
    log.info("Processing Bronze lines with load_ts > %s", watermark)
    return watermark


# ---------- Step 2: read Bronze ----------
def read_new_bronze(fs, watermark):
    """Pull in only the Bronze lines Silver hasn't seen yet.
    First we skip any load_date/load_hr folder older than the watermark's hour,
    using just the folder name, so we never open old files. Inside the folders
    we do open, we keep only lines whose load_ts is after the watermark.
    The index is reset after filtering so row numbers line up again later."""
    watermark_hour = watermark.replace(minute=0, second=0, microsecond=0)
    rows = []
    files_read = 0
    for path in sorted(fs.glob(f"{config.BRONZE_PATH}/load_date=*/load_hr=*/*.jsonl")):
        date_part = path.split("load_date=")[1][:10]
        hr_part = path.split("load_hr=")[1][:2]
        folder_time = datetime.strptime(f"{date_part}T{hr_part}", "%Y-%m-%dT%H").replace(tzinfo=timezone.utc)
        if folder_time < watermark_hour:
            continue
        rows.extend(utils.read_jsonl(fs, path))
        files_read += 1

    raw = pd.DataFrame({"record": rows})
    if raw.empty:
        return raw
    raw["load_ts"] = pd.to_datetime([r.get("load_ts") for r in rows], utc=True)
    raw = raw[raw["load_ts"] > watermark].reset_index(drop=True)
    log.info("Read %d new Bronze lines from %d files", len(raw), files_read)
    return raw


# ---------- Step 3a: flatten ----------
def quantity(props, key):
    """NWS wraps most measurements as {"unitCode": ..., "value": ...}.
    Return just the number, or None when NWS left it blank (gusts are often
    blank, and that is a real 'no gust', so we keep it as missing, not 0)."""
    item = props.get(key)
    if isinstance(item, dict):
        return item.get("value")
    return item


def wind_kmh(props, key):
    """Wind speeds should arrive in km/h, but a few stations report m/s.
    Read the unit code and convert so the whole column is one unit."""
    item = props.get(key)
    if not isinstance(item, dict) or item.get("value") is None:
        return None
    value = item["value"]
    if str(item.get("unitCode", "")).endswith("m_s-1"):
        value = value * 3.6
    return value


def pa_to_hpa(value):
    """Pressure comes in pascals; hectopascals (millibars) are what people read."""
    return None if value is None else value / 100


def station_id_of(props):
    """Newer responses carry stationId directly. Older ones only have the
    station URL (.../stations/KSLC), so fall back to its last piece."""
    if props.get("stationId"):
        return props["stationId"]
    station_url = props.get("station") or ""
    return station_url.rstrip("/").split("/")[-1] or None


def clouds(props):
    """Squash the list of cloud layers into two columns: the most covered
    amount (e.g. OVC) and the ceiling, which is the height of the lowest
    broken/overcast/obscured layer. A clear sky gives no ceiling."""
    layers = props.get("cloudLayers") or []
    amounts = [l.get("amount") for l in layers if l.get("amount") in CLOUD_ORDER]
    cover = max(amounts, key=CLOUD_ORDER.index) if amounts else None
    bases = [quantity(l, "base") for l in layers if l.get("amount") in ("BKN", "OVC", "VV")]
    bases = [b for b in bases if b is not None]
    return cover, (min(bases) if bases else None)


def present_weather(props):
    """presentWeather is a list (fog AND light snow can happen together).
    Keep the METAR codes as one string, like '-SN BR', so nothing is lost."""
    items = props.get("presentWeather") or []
    codes = [i.get("rawString") for i in items if i.get("rawString")]
    return " ".join(codes) if codes else None


def flatten_one(record):
    """Turn one Bronze line (a GeoJSON feature plus load_ts) into one flat
    dict. Bronze might save the whole feature or just its properties, so
    handle both. Missing fields come out as None instead of crashing."""
    props = record.get("properties", record)
    coords = (record.get("geometry") or {}).get("coordinates") or [None, None]
    cover, ceiling = clouds(props)
    return {
        "station_id": station_id_of(props),
        "station_name": props.get("stationName"),
        "obs_id": record.get("id") or props.get("@id"),
        "obs_ts": props.get("timestamp"),
        "longitude": coords[0],
        "latitude": coords[1],
        "elevation_m": quantity(props, "elevation"),
        "temp_c": quantity(props, "temperature"),
        "dewpoint_c": quantity(props, "dewpoint"),
        "rel_humidity_pct": quantity(props, "relativeHumidity"),
        "wind_chill_c": quantity(props, "windChill"),
        "heat_index_c": quantity(props, "heatIndex"),
        "wind_dir_deg": quantity(props, "windDirection"),
        "wind_speed_kmh": wind_kmh(props, "windSpeed"),
        "wind_gust_kmh": wind_kmh(props, "windGust"),
        "pressure_hpa": pa_to_hpa(quantity(props, "barometricPressure")),
        "sea_level_pressure_hpa": pa_to_hpa(quantity(props, "seaLevelPressure")),
        "visibility_m": quantity(props, "visibility"),
        "precip_1h_mm": quantity(props, "precipitationLastHour"),
        "precip_3h_mm": quantity(props, "precipitationLast3Hours"),
        "precip_6h_mm": quantity(props, "precipitationLast6Hours"),
        "max_temp_24h_c": quantity(props, "maxTemperatureLast24Hours"),
        "min_temp_24h_c": quantity(props, "minTemperatureLast24Hours"),
        "cloud_cover": cover,
        "ceiling_m": ceiling,
        "text_description": props.get("textDescription") or None,
        "present_weather": present_weather(props),
        "raw_message": props.get("rawMessage") or None,
    }


def flatten(raw):
    """Flatten every Bronze line and fix the types.
    Numbers go through to_numeric so a column that is empty for the whole
    batch (very common for wind_gust_kmh) is still a float column, not object.
    Rows with no station or no timestamp can't be keyed or partitioned, so
    they're dropped here and the count is logged so it's never silent."""
    df = pd.DataFrame([flatten_one(r) for r in raw["record"]])
    df["load_ts"] = raw["load_ts"].values

    df["obs_ts"] = pd.to_datetime(df["obs_ts"], utc=True, errors="coerce")
    for col in NUMERIC_COLUMNS:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")

    bad = df["obs_ts"].isna() | df["station_id"].isna()
    if bad.any():
        log.warning("Dropping %d Bronze lines with no station or timestamp", int(bad.sum()))
    return df[~bad].reset_index(drop=True)


# ---------- Step 3b: dedupe ----------
def dedupe(df):
    """Keep one row per station per observation time. When the same
    observation was pulled more than once (overlapping Bronze windows, a
    retried run, or a replay) the copy with the newest load_ts wins, because
    NWS may have quality-controlled the values since the earlier pull.
    mergesort is stable, so ties keep the most recently appended row."""
    df = df.sort_values("load_ts", kind="mergesort")
    return df.drop_duplicates(KEY, keep="last").reset_index(drop=True)


# ---------- Step 3c: derived columns ----------
def shift_for_hour(hour):
    """Look up which named shift a local hour belongs to, using config.SHIFTS.
    A shift like night (22 -> 6) wraps past midnight, so it's handled separately."""
    for name, (start, end) in config.SHIFTS.items():
        if start < end and start <= hour < end:
            return name
        if start > end and (hour >= start or hour < end):
            return name
    return "unassigned"


def wraps_midnight(shift):
    """True for a shift that starts one day and ends the next (night)."""
    start, end = config.SHIFTS.get(shift, (0, 24))
    return start > end


def weather_flags(df):
    """Mark fog, rain and snow from the METAR codes (e.g. 'FG', '-RA', 'SN')
    and, as a backup, from the plain-English textDescription. One observation
    can be several at once, so these are three separate True/False columns.
    weather_category picks a single label for simple pie/bar charts, with
    snow > rain > fog as the priority because that's the order of impact."""
    codes = df["present_weather"].fillna("").str.upper()
    text = df["text_description"].fillna("").str.lower()

    df["is_fog"] = codes.str.contains(r"FG|BR", regex=True) | text.str.contains(r"fog|mist", regex=True)
    df["is_rain"] = codes.str.contains(r"RA|DZ", regex=True) | text.str.contains(r"rain|drizzle", regex=True)
    df["is_snow"] = codes.str.contains(r"SN|SG", regex=True) | text.str.contains(r"snow", regex=True)

    has_other = (codes != "")
    df["weather_category"] = "none"
    df.loc[has_other, "weather_category"] = "other"
    df.loc[df["is_fog"], "weather_category"] = "fog"
    df.loc[df["is_rain"], "weather_category"] = "rain"
    df.loc[df["is_snow"], "weather_category"] = "snow"
    return df


def add_columns(df):
    """Add the partition keys and the columns Gold and the dashboard need.
    Partition keys (obs_date, obs_hr) come from the UTC observation time,
    not the load time. Local Mountain time and the shift are extra columns
    only; they never decide which folder a row lands in, so daylight saving
    changes can't split or double an hour of data."""
    df["obs_date"] = df["obs_ts"].dt.strftime("%Y-%m-%d")
    df["obs_hr"] = df["obs_ts"].dt.strftime("%H")

    local = df["obs_ts"].dt.tz_convert(config.LOCAL_TZ)
    df["obs_ts_local"] = local.dt.tz_localize(None)          # wall-clock time, no offset, easy for Tableau
    df["local_date"] = local.dt.strftime("%Y-%m-%d")
    df["local_hr"] = local.dt.hour.astype("int64")
    df["local_dow"] = local.dt.day_name()
    df["shift"] = df["local_hr"].apply(shift_for_hour)

    # A 02:00 observation belongs to the night shift that STARTED the evening before
    start_of_shift_day = local.dt.normalize()
    rolled_back = df["shift"].apply(wraps_midnight) & (df["local_hr"] < 12)
    start_of_shift_day = start_of_shift_day.where(~rolled_back, start_of_shift_day - pd.Timedelta(days=1))
    df["shift_date"] = start_of_shift_day.dt.strftime("%Y-%m-%d")

    df["temp_f"] = df["temp_c"] * 9 / 5 + 32
    df["wind_speed_mph"] = df["wind_speed_kmh"] / 1.609344
    df["wind_gust_mph"] = df["wind_gust_kmh"] / 1.609344     # stays NaN when there was no gust
    df["visibility_mi"] = df["visibility_m"] / 1609.344
    df["has_gust"] = df["wind_gust_kmh"].notna()
    df["is_low_visibility"] = df["visibility_m"] < config.LOW_VISIBILITY_M

    df = weather_flags(df)
    return df[SILVER_COLUMNS]


# ---------- Step 4: write ----------
def write_partitions(fs, df):
    """Write each obs_date/obs_hr group to its own Silver folder.
    If that partition already has a file, read it, add the new rows, dedupe
    again on (station_id, obs_ts), and OVERWRITE the whole file. That's what
    makes re-running Silver on the same Bronze data harmless: the row count
    stays the same instead of doubling. Partitions this batch didn't touch
    are never opened."""
    for (obs_date, obs_hr), new_part in df.groupby(["obs_date", "obs_hr"]):
        path = f"{config.SILVER_PATH}/obs_date={obs_date}/obs_hr={obs_hr}/part-0.parquet"
        if fs.exists(path):
            old = utils.read_parquet(fs, path)
            merged = dedupe(pd.concat([old, new_part], ignore_index=True))
        else:
            merged = new_part
        merged = merged.sort_values(KEY)[SILVER_COLUMNS]
        utils.write_parquet(fs, path, merged)
        log.info("Wrote %d rows to %s", len(merged), path)
