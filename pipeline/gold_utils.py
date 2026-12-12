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
    """Read every Silver partition for the given days."""
    frames = [
        utils.read_parquet_folder(
            fs,
            f"{config.SILVER_PATH}/obs_date={day}/obs_hr=*/*.parquet"
        )
        for day in days
    ]
    silver = pd.concat(frames, ignore_index=True)
    log.info("Read %d Silver rows", len(silver))
    return silver

def aggregate_visibility(silver):
    # Group observations by local hour to show visibility trends.
    silver = silver.copy()
    silver["timestamp"] = silver["obs_ts_local"].dt.floor("h")
    visibility = (
        silver.groupby(
            ["timestamp", "shift"], as_index=False
        )
        .agg(
            avg_visibility=("visibility_mi", "mean"),
            min_visibility=("visibility_mi", "min"),
            observation_count=("visibility_mi", "count")
        )
        .sort_values("timestamp")
    )
    return visibility

def aggregate_peak_gust(silver):
    # Find the strongest recorded wind gust during each shift.
    peak_gust = (
        silver.groupby(["shift_date", "shift"], as_index=False)
        .agg(peak_gust=("wind_gust_mph", "max"))
        .sort_values(["shift_date", "shift"]))
    return peak_gust

def aggregate_weather_counts(silver):
    # Count observations containing fog, rain, or snow by shift.
    weather_counts = (
        silver.groupby(["shift_date", "shift"], as_index=False)
        .agg(
            fog_count=("is_fog", "sum"),
            rain_count=("is_rain", "sum"),
            snow_count=("is_snow", "sum")
            )
        .sort_values(["shift_date", "shift"]))
    return weather_counts

def filter_days(num_days=3):
    # Generate UTC partition dates to retrieve recent Silver observations.
    today = datetime.now(timezone.utc).date()

    return [
        (today - timedelta(days=i)).isoformat()
        for i in range(num_days)
    ]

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

def export_csvs(fs, days):
    # Combine the three reporting dates into dashboard-ready CSVs.
    for table in config.GOLD_TABLES:
        frames = [
            utils.read_parquet_folder(fs, f"{config.GOLD_PATH}/{table}/shift_date={day}/*.parquet")
            for day in days
        ]
        full = pd.concat(frames, ignore_index=True)
        path = f"{config.GOLD_PATH}/tableau/{table}.csv"
        utils.write_csv(fs, path, full)
        log.info("Exported %d rows to %s", len(full), path)

def write_day(fs, day, s):
    # Build and overwrite each Gold table for a reporting date.
    for table in config.GOLD_TABLES:
        df = BUILDERS[table](s)
        path = (f"{config.GOLD_PATH}/{table}/" f"shift_date={day}/part-0.parquet")
        utils.write_parquet(fs, path, df)

        log.info("Wrote %d rows to %s", len(df), path)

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

