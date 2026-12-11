"""
silver_utils.py
Helper functions for the Silver layer.
Silver takes the raw NWS weather reports from Bronze and turns them into
one clean table with one row per station per time.
"""

import re
from datetime import datetime, timezone

import pandas as pd

import config
import utils

log = utils.get_logger("silver")

# What makes a row unique: the station plus the time of the report.
KEY = ["station_id", "obs_ts"]

# Every Silver file gets these columns in this order, so Gold can read them all the same way.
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

# Columns that should always be numbers
NUMERIC_COLUMNS = [
    "latitude", "longitude", "elevation_m", "temp_c", "dewpoint_c", "rel_humidity_pct",
    "wind_chill_c", "heat_index_c", "wind_dir_deg", "wind_speed_kmh", "wind_gust_kmh",
    "pressure_hpa", "sea_level_pressure_hpa", "visibility_m", "precip_1h_mm",
    "precip_3h_mm", "precip_6h_mm", "max_temp_24h_c", "min_temp_24h_c", "ceiling_m",
]

# Cloud amounts from least cloudy to most cloudy.
CLOUD_ORDER = ["CLR", "SKC", "FEW", "SCT", "BKN", "OVC", "VV"]


# ---------- Step 1: watermark ----------
def get_watermark(fs):
    """"Checking the bookmark so we can see where Silver stopped the last time. If there isn't a bookmark present yet, so we will start from the year 2000, this way we can grab everything we need. """
    watermark = utils.read_watermark(fs, config.SILVER_WATERMARK)
    if watermark is None:
        watermark = datetime(2000, 1, 1, tzinfo=timezone.utc)
        log.info("No Silver watermark yet, processing all of Bronze.")
    log.info("Processing Bronze lines with load_ts > %s", watermark)
    return watermark


# ---------- Step 2: read Bronze ----------
def read_new_bronze(fs, watermark):
    """Reading only the bronze files that we haven't processed yet. We will skip old folders by name, so we only keep rows newer than the bookmark. Also reset the row numbers at the end, this is so things line up later on"""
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
    """NWS is sending numbers like {"unitCode": ..., "value": 4}. We want to just grab the number. If it is missing (such as no gust), we will leave it blank instead of making it 0."""
    item = props.get(key)
    if isinstance(item, dict):
        return item.get("value")
    return item


def wind_kmh(props, key):
    """Get a wind speed in km/h. There's a few stations that send m/s, so I will convert those to km/h."""
    item = props.get(key)
    if not isinstance(item, dict) or item.get("value") is None:
        return None
    value = item["value"]
    if str(item.get("unitCode", "")).endswith("m_s-1"):
        value = value * 3.6
    return value


def pa_to_hpa(value):
    """Turn pressure from pascals into hPa which is the normal weather reporting unit."""
    return None if value is None else value / 100


def station_id_of(props):
    """Getting the stations code. For example KSLC, using stationId if its present, if it isn't then we will take the last part of the station link."""
    if props.get("stationId"):
        return props["stationId"]
    station_url = props.get("station") or ""
    return station_url.rstrip("/").split("/")[-1] or None


def clouds(props):
    """Turning the list of cloud layers into two different things. First how cloudy it is overall, and second how high the lowest thick cloud layer is."""
    layers = props.get("cloudLayers") or []
    amounts = [l.get("amount") for l in layers if l.get("amount") in CLOUD_ORDER]
    cover = max(amounts, key=CLOUD_ORDER.index) if amounts else None
    bases = [quantity(l, "base") for l in layers if l.get("amount") in ("BKN", "OVC", "VV")]
    bases = [b for b in bases if b is not None]
    return cover, (min(bases) if bases else None)


def present_weather(props):
    """Transforming the weather codes into one single string such as -SN BR, which would represent snow and mist."""
    items = props.get("presentWeather") or []
    codes = [i.get("rawString") for i in items if i.get("rawString")]
    return " ".join(codes) if codes else None


def flatten_one(record):
    """Making one messy nested weather report into one flat row. Anything that is missing will become blank, this is so the code doesn't crash."""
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
    """Flattening every report, important to make sure number columns are actually numbers. Drop any report that has no time or station, we can't file those."""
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
    """Keep one row per station per time. If the same report showed up twice, we will keep the one we loaded most recently."""
    df = df.sort_values("load_ts", kind="mergesort")
    return df.drop_duplicates(KEY, keep="last").reset_index(drop=True)


# ---------- Step 3c: derived columns ----------
def shift_for_hour(hour):
    """Tell which shift, day, swing, night a local hour fall in. Night goes past midnight so that would get its own check."""
    for name, (start, end) in config.SHIFTS.items():
        if start < end and start <= hour < end:
            return name
        if start > end and (hour >= start or hour < end):
            return name
    return "unassigned"


def wraps_midnight(shift):
    """True if the shift crosses into midnight, only night will."""
    start, end = config.SHIFTS.get(shift, (0, 24))
    return start > end


def weather_flags(df):
    """Mark each report as fog, rain and or snow using weather codes and text description. Then give it a main label for simple charts."""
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
    """Add extra columns: UTC date and hour used for folders, Mountain time, the shift, US units, and yes/no weather columns. Folders use UTC so that the daylight saving change won't mess them up."""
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
    """Save each hour of data into its own folder. If that folder already has data then combine the old plus the new, then remove duplicates and overwrite the file. Running it twice won't double the rows."""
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
