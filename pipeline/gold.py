"""
gold.py  (Layer 3 of 3)

Build the tables Tableau reads, partitioned by event_date.

Gold has no watermark. USGS keeps revising earthquakes for a few days, so
every run simply REBUILDS the last GOLD_REBUILD_DAYS days from Silver and
overwrites those day partitions. Older days never change.
"""

import utils
import gold_utils
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

log = utils.get_logger("gold")


def main():
    log.info("Starting Gold pipeline")
    fs = utils.get_fs()
    today = datetime.now(ZoneInfo("America/Denver")).date()

    days = [
        (today - timedelta(days=i)).isoformat()
        for i in range(3)
        ]

    # Read additional UTC partitions to capture overnight shifts.
    silver_days = gold_utils.filter_days(5)
    silver = gold_utils.read_silver(fs, silver_days)

    for day in days:
        daily_silver = silver[silver["shift_date"] == day]
        gold_utils.write_day(fs, day, daily_silver)

    gold_utils.export_csvs(fs, days)
    log.info("Gold pipeline completed successfully")


if __name__ == "__main__":
    main()