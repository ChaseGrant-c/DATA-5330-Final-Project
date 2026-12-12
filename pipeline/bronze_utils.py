"""
bronze_utils.py
Functions used only by the Bronze layer.
"""

from datetime import timedelta

import requests

import config
import utils

log = utils.get_logger("bronze")


def get_start_time(fs, end):
    """Where the last successful run stopped. On the very first run there is
    no watermark, so look back seven days instead."""
    start = utils.read_watermark(fs, config.BRONZE_WATERMARK)
    if start is None:
        start = end - timedelta(hours=config.FIRST_RUN_LOOKBACK_HOURS)
        log.info("First run, no watermark. Looking back %d hours.", config.FIRST_RUN_LOOKBACK_HOURS)
    log.info("Start time: %s", start)
    return start


def fetch_events(start, end):
    """Fetch all pages in the time window before Bronze writes anything."""
    if not config.NWS_CONTACT_EMAIL.strip():
        raise ValueError("Set NWS_CONTACT_EMAIL in pipeline/.env")

    headers = {
        "User-Agent": f"DATA5330-Weather-Pipeline ({config.NWS_CONTACT_EMAIL})",
        "Accept": "application/geo+json",
    }
    params = {"start": utils.to_text(start), "end": utils.to_text(end), "limit": 100}
    url = config.NWS_URL
    events = []

    while url:
        response = requests.get(url, headers=headers, params=params, timeout=60)
        response.raise_for_status()
        page = response.json()
        events.extend(page["features"])
        url = (page.get("pagination") or {}).get("next")
        params = None  # The next-page URL already includes its query parameters.

    log.info("NWS returned %d observations", len(events))
    return events


def write_events(fs, events, run_ts):
    """Write the events, untouched except for a load_ts stamp, into this run's
    partition folder:  bronze/nws/load_date=YYYY-MM-DD/load_hr=HH/events_HHMMSS.jsonl
    The file name carries the run time so two runs in the same hour never overwrite each other."""
    for event in events:
        event["load_ts"] = utils.to_text(run_ts)
    path = (f"{config.BRONZE_PATH}/load_date={run_ts:%Y-%m-%d}/load_hr={run_ts:%H}"
            f"/events_{run_ts:%H%M%S}.jsonl")
    utils.write_jsonl(fs, path, events)
    log.info("Wrote %d lines to %s", len(events), path)
