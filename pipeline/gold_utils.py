"""
gold_utils.py
Functions used only by the Gold layer.
"""

from datetime import datetime, timedelta, timezone

import pandas as pd

import config
import utils

log = utils.get_logger("gold")

def read_silver(fs, days):
    """Every Silver partition for the given days, as one DataFrame."""
    frames = [utils.read_parquet_folder(fs, f"{config.SILVER_PATH}/event_date={day}/event_hr=*/*.parquet")
              for day in days]
    silver = pd.concat(frames, ignore_index=True)
    log.info("Read %d Silver rows", len(silver))
    return silver

def aggregate_visibility(silver):
    visibility = (
        silver.groupby(
            ["event_date", "event_hr", "shift"],
            as_index=False
        )
        .agg(
            avg_visibility=("visibility_miles", "mean"),
            min_visibility=("visibility_miles", "min"),
            observation_count=("visibility_miles", "count")
        )
        .sort_values(["event_date", "event_hr"])
    )
    return visibility

def aggregate_peak_gust(silver):
    peak_gust = (
        silver.groupby(
            ["event_date", "shift"],
            as_index=False
        )
        .agg(
            peak_gust=("wind_gust_mph", "max")
        )
        .sort_values(["event_date", "shift"])
    )
    return peak_gust

def aggregate_weather_counts(silver):
    weather_counts = (
        silver.groupby(
            ["event_date", "shift"],
            as_index=False
        )
        .agg(
            fog_count=("is_fog", "sum"),
            rain_count=("is_rain", "sum"),
            snow_count=("is_snow", "sum")
        )
        .sort_values(["event_date", "shift"])
    )
    return weather_counts

def filter_days():
    today = datetime.now(timezone.utc).date()
    days = [
        (today - timedelta(days=i)).isoformat()
        for i in range(3)
    ]
    return days

def export_csvs(fs, days):
    """Combine the selected Gold date partitions into CSVs for Tableau."""
    for table in config.GOLD_TABLES:
        frames = [
            utils.read_parquet_folder(
                fs,
                f"{config.GOLD_PATH}/{table}/event_date={day}/*.parquet"
            )
            for day in days
        ]
        full = pd.concat(frames, ignore_index=True)
        path = f"{config.GOLD_PATH}/tableau/{table}.csv"
        utils.write_csv(fs, path, full)
        log.info("Exported %d rows to %s", len(full), path)

BUILDERS = {
    "visibility": aggregate_visibility,
    "peak_gust": aggregate_peak_gust,
    "weather_counts": aggregate_weather_counts
}

def export_csvs(fs):
    """Concatenate every day partition of each table into one CSV for Tableau."""
    for table in config.GOLD_TABLES:
        full = utils.read_parquet_folder(fs, f"{config.GOLD_PATH}/{table}/event_date=*/*.parquet")
        path = f"{config.GOLD_PATH}/tableau/{table}.csv"
        utils.write_csv(fs, path, full)
        log.info("Exported %d rows to %s", len(full), path)

"""
# Columns kept in the event-level Gold tables (events and alerts)
EVENT_COLUMNS = [
    "id", "event_ts", "event_date", "event_hr", "event_dow", "mag", "mag_type", "mag_class",
    "depth_km", "depth_class", "latitude", "longitude", "place", "nearest_place", "region",
    "distance_km", "direction", "type", "status", "is_reviewed", "felt", "cdi", "mmi",
    "alert", "tsunami", "sig", "is_felt", "is_significant", "nst", "gap", "rms", "dmin",
    "net", "hours_to_update", "url", "load_ts",
]


def days_to_rebuild():
    Today and the previous GOLD_REBUILD_DAYS-1 days, as 'YYYY-MM-DD' strings.
    today = utils.now_utc().date()
    days = [(today - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(config.GOLD_REBUILD_DAYS)]
    log.info("Rebuilding Gold for %s", days)
    return days

# ---------- One function per Gold table. Each takes one day of Silver, returns one DataFrame ----------
def build_events(s):
    Cleaned event-level rows for the map and detail views.
    return s[EVENT_COLUMNS]


def build_hourly_summary(s):
    One row per hour.
    return s.groupby(["event_date", "event_hr"]).agg(
        event_count=("id", "count"),
        max_mag=("mag", "max"),
        avg_mag=("mag", "mean"),
        avg_depth_km=("depth_km", "mean"),
        felt_reports=("felt", "sum"),
        reviewed_count=("is_reviewed", "sum"),
        significant_count=("is_significant", "sum"),
    ).reset_index()


def build_region_daily(s):
    One row per region per day.
    return s.groupby(["event_date", "region"]).agg(
        event_count=("id", "count"),
        max_mag=("mag", "max"),
        avg_mag=("mag", "mean"),
        avg_depth_km=("depth_km", "mean"),
        felt_reports=("felt", "sum"),
    ).reset_index()


def build_alerts(s):
    Events worth a second look: PAGER alert, tsunami flag, or high significance.
    mask = s["alert"].notna() | (s["tsunami"] == 1) | s["is_significant"]
    return s[mask][EVENT_COLUMNS]
"""

