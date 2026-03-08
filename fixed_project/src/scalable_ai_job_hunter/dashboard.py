import streamlit as st
import sqlite3
import pandas as pd

DB = "data/jobs.db"

st.title("AI Job Hunter Dashboard")

conn = sqlite3.connect(DB)

try:
    df = pd.read_sql("SELECT * FROM jobs", conn)
except:
    st.warning("No jobs found yet.")
    st.stop()

# add applied column if missing
if "applied" not in df.columns:
    df["applied"] = 0

st.metric("Total Jobs Scraped", len(df))

applied = df[df["applied"] == 1]

st.metric("Jobs Applied", len(applied))

pending = df[df["applied"] == 0]

st.metric("Pending Jobs", len(pending))

st.subheader("Job Listings")

st.dataframe(df)