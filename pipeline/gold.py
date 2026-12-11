"""
gold.py  (Layer 3 of 3)

Build the tables Tableau reads, partitioned by event_date.

Gold has no watermark. USGS keeps revising earthquakes for a few days, so
every run simply REBUILDS the last GOLD_REBUILD_DAYS days from Silver and
overwrites those day partitions. Older days never change.
"""

import utils
import gold_utils

log = utils.get_logger("gold")

def main():
    log.info("Starting Gold pipeline")
    fs = utils.get_fs

    days = gold_utils.filter_days()
    silver_data = gold_utils.read_silver(fs, days)

    for day in days:
        daily_silver = silver_data[
            silver_data["event_date"].astype(str) == day
        ]
        gold_utils.write_day(fs, day, daily_silver)

    gold_utils.export_csv_files(fs, days)
    log.info("Gold pipeline ran successfully")

if __name__ == "__main__":
    main()