"""
config.py
Every setting in one place. Secrets come from environment variables
(copy .env.example to pipeline/.env on your laptop; the DAG sets them on the VM).
"""

import os
from dotenv import load_dotenv

load_dotenv()

### GENERIC CONFIG ###########################################################

# Azure storage account with hierarchical namespace ON, and one of its access keys
STORAGE_ACCOUNT = os.environ["STORAGE_ACCOUNT"]
STORAGE_KEY = os.environ["STORAGE_KEY"]

# Where watermark files live. Format for every path is "container/folder".
WATERMARK_PATH = "meta/watermarks"

# One timestamp format for the whole pipeline, always UTC: 2026-11-01T13:00:08Z
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


### BRONZE CONFIG ############################################################

NWS_URL = "https://api.weather.gov/stations/KSLC/observations"
NWS_CONTACT_EMAIL = os.getenv("NWS_CONTACT_EMAIL", "")
BRONZE_PATH = "bronze/nws"
BRONZE_WATERMARK = "nws_to_bronze"
FIRST_RUN_LOOKBACK_HOURS = 7 * 24


### SILVER CONFIG ############################################################

SILVER_PATH = "silver/observations"
SILVER_WATERMARK = "bronze_to_silver"

# Partitions stay in UTC. This zone is only for the local-time and shift columns.
LOCAL_TZ = "America/Denver"

# Work shifts in LOCAL hours: name -> (start hour, end hour). End is exclusive.
# A shift whose end is smaller than its start wraps past midnight (night).
SHIFTS = {
    "day":   (6, 14),
    "swing": (14, 22),
    "night": (22, 6),
}

# Visibility under this many meters counts as low visibility (1 statute mile)
LOW_VISIBILITY_M = 1609


### GOLD CONFIG ##############################################################

GOLD_PATH = "gold/observations"
GOLD_TABLES = ["visibility", "peak_gust", "weather_counts"]
GOLD_REBUILD_DAYS = 3               # Gold rebuilds the last N days every run
