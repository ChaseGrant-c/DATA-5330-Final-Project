"""
bronze.py  (Layer 1 of 3)

Fetch KSLC weather observations and store one observation per JSONL line.
"""

import config
import utils
import bronze_utils

log = utils.get_logger("bronze")


def main():
    fs = utils.get_fs()

    run_ts = utils.now_utc()
    start = bronze_utils.get_start_time(fs, run_ts)
    events = bronze_utils.fetch_events(start, run_ts)
    bronze_utils.write_events(fs, events, run_ts)     # 4. write this run's partition
    utils.write_watermark(fs, config.BRONZE_WATERMARK, run_ts)   # 5. only after step 4 worked

    log.info("Watermark moved to %s. Bronze done.", run_ts)


if __name__ == "__main__":
    utils.run(main, "bronze")
