# Everybody put in the variables that we need to use here
# Import this file into your python files then we will all have the same variables 
API_BASE_URL = "https://api.weather.gov"

STATION_ID = "KLGU"

API_LINK = f"{API_BASE_URL}/stations/{STATION_ID}/observations"

API_LIMIT = 500
API_TIMEOUT = 30

INITIAL_LOOKBACK_DAYS = 3
GOLD_LOOKBACK_DAYS = 3

TIMEZONE = "America/Denver"

INGESTION_INTERVAL_HOURS = 2

print(API_LINK)