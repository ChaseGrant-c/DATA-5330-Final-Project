# this page won't run if you don't have streamlit installed, run pip install streamlit if you don't.
import streamlit as st
import pandas as pd
import utils
import config

st.set_page_config(
    page_title="Weather Dashboard",
    layout="wide"
)

st.title("Weather Operations Dashboard")

fs = utils.get_fs()


def load_data(table):
    path = f"{config.GOLD_PATH}/tableau/{table}.csv"

    with fs.open(path, "rb") as file:
        return pd.read_csv(file)


visibility = load_data("visibility")
gusts = load_data("peak_gust")
weather = load_data("weather_counts")

# Stakeholder filter
shift = st.sidebar.selectbox(
    "Select Shift",
    ["All"] + sorted(gusts["shift"].dropna().unique().tolist())
)

if shift != "All":
    visibility = visibility[visibility["shift"] == shift]
    gusts = gusts[gusts["shift"] == shift]
    weather = weather[weather["shift"] == shift]

# KPI
st.metric(
    "Peak Wind Gust (mph)",
    gusts["peak_gust"].max()
)

# Visibility time series
st.subheader("Visibility Over Time")

visibility["timestamp"] = pd.to_datetime(
    visibility["timestamp"]
)

st.line_chart(
    visibility.sort_values("timestamp"),
    x="timestamp",
    y=["avg_visibility", "min_visibility"],
    x_label="Local Time",
    y_label="Visibility (Miles)"
)

# Peak gust by shift
st.subheader("Peak Gust by Shift")

st.bar_chart(
    gusts.groupby("shift")["peak_gust"].max()
)

# Weather counts by shift
st.subheader("Weather Conditions by Shift")

st.bar_chart(
    weather.groupby("shift")[
        ["fog_count", "rain_count", "snow_count"]
    ].sum(),
    stack=False
)