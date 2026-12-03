"""
app.py: SafeStay Seattle (Task 5). Run with:  streamlit run app.py

==================== WHERE EVERY NUMBER IN THIS APP COMES FROM ====================
All data from other tasks is imported in ONE file, src/assistant/data_sources.py
(its header lists the exact function signatures and columns assumed):

  Task 2  analytics.neighborhood_outlook.get_monthly_outlook(month)
              -> reported-incident averages per neighborhood (from Task 1's parquet)
  Task 4  travel.hotel_search.search_hotels(check_in, nights, guests, budget)
          travel.hotel_search.get_nearby_hotels(hotel_id, hotels, radius_km)
              -> Xotelo hotel prices (live or cached, with retrieved_at), 2 km neighbors
  Task 6  analytics.best_months.get_best_months()
              -> temperature (city_temperature.csv) + incident scoring of the 12 months
  Task 8  travel.recommendations.rank_attractions(month, outlook, hotels)
          travel.recommendations.rank_neighborhoods(month, outlook, hotels, budget)
              -> OpenStreetMap attractions and neighborhood rankings
If one of these can't be imported, a MOCK stand-in is used and a warning is shown.

Own code (Task 3/5 owner):  llm_clients.py (Groq gpt-oss-120b via call_llm*),
number_check.py (validate_numbers), trip_assistant.py (extraction, routing, answers).
Output file: t5_transcripts.md in the shared outputs folder (see llm_clients.OUTPUTS_DIR).
====================================================================================
"""
import calendar
import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
for sub in ("src", "src/assistant", "src/llm", "src/ai"):      # where our modules may live
    if (ROOT / sub).is_dir() and str(ROOT / sub) not in sys.path:
        sys.path.insert(0, str(ROOT / sub))

import data_sources as ds            # noqa: E402  (adapter to Tasks 2, 4, 6, 8)
import trip_assistant as ta          # noqa: E402
from llm_clients import OUTPUTS_DIR  # noqa: E402

st.set_page_config(page_title="SafeStay Seattle", page_icon="\U0001F4CD", layout="wide")

def reset_conversation():
    st.session_state.messages = []
    st.session_state.trip_state = {"details": {}, "intents": []}


# While the script is running (i.e. a request is being processed) replace the send arrow in
# the chat input with a spinner. Relies on Streamlit's own markup: the app root carries
# data-test-script-state="running" and the send button has data-testid="stChatInputSubmitButton".
st.markdown(
    """
    <style>
    .stApp[data-test-script-state="running"] [data-testid="stChatInputSubmitButton"] svg,
    .stApp[data-test-script-state="running"] [data-testid="stChatInput"] button svg {
        display: none;
    }
    .stApp[data-test-script-state="running"] [data-testid="stChatInputSubmitButton"]::after,
    .stApp[data-test-script-state="running"] [data-testid="stChatInput"] button::after {
        content: "";
        display: block;
        width: 18px;
        height: 18px;
        border: 2px solid rgba(128, 128, 128, 0.35);
        border-top-color: currentColor;
        border-radius: 50%;
        animation: safestay-spin 0.8s linear infinite;
    }
    .stApp[data-test-script-state="running"] [data-testid="stChatInput"] button {
        pointer-events: none;
    }
    @keyframes safestay-spin { to { transform: rotate(360deg); } }
    </style>
    """,
    unsafe_allow_html=True,
)

st.session_state.setdefault("messages", [])
st.session_state.setdefault("trip_state", {"details": {}, "intents": []})


def show_tables(tables):
    for title, df in tables:
        st.caption(title)
        st.dataframe(df, hide_index=True)


def render(msg):
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        show_tables(msg.get("tables", []))
        if msg.get("sources"):
            with st.expander("Sources and checks"):
                for s in msg["sources"]:
                    st.markdown(f"- {s}")
                meta = msg.get("meta", {})
                if meta.get("number_check_passed"):
                    st.markdown("- Every number in this summary was checked against the "
                                "tables above (written by openai/gpt-oss-120b on Groq).")
                st.caption(f"{meta.get('elapsed_s')} s, {meta.get('llm_calls')} LLM API calls, "
                           f"{meta.get('cache_hits')} cached LLM answers")


# ----------------------------------------------------------------- sidebar
with st.sidebar:
    st.header("SafeStay Seattle")
    st.button("New conversation", on_click=reset_conversation)
    label = st.text_input("Label", value="Hotel request")
    if st.button("Save this conversation") and st.session_state.messages:
        path = ta.save_transcript(st.session_state.messages, label)
        st.success(f"Appended to {path}")
    if ds.IS_MOCK:
        st.warning("MOCK DATA for: " + ", ".join(ds.MOCK_SOURCES))
    
    # debug
    # st.header("DEV - DEBUG")
    # st.subheader("Save for t5_transcripts.md")
    st.subheader("Trip details collected")
    st.json(st.session_state.trip_state["details"])
    # st.caption("GROQ_API_KEY: " + ("configured" if os.getenv("GROQ_API_KEY") else "MISSING"))
    # st.caption(f"Outputs folder: {OUTPUTS_DIR}")

CHAT_HINT = "e.g. 3 nights from July 10, 2027, 2 guests, $180 a night, museums"
has_reply = any(m["role"] == "assistant" for m in st.session_state.messages)

# Before the first reply the input sits inline under the intro text. After any assistant
# message it is created at the top level of the script, which Streamlit pins to the bottom
# of the screen (chat_input is only pinned when it is not inside a tab or container).
bottom_prompt = st.chat_input(CHAT_HINT, key="chat_box") if has_reply else None

tab_chat, tab_map = st.tabs(["AI Assistant", "Explore Seattle"])

# -------------------------------------------------------------------- chat
with tab_chat:
    st.write("Ask about Seattle hotels, reported incidents by neighborhood, the best month "
             "to visit, or places to see. I search and compare prices; I can't book.")
    for m in st.session_state.messages:
        render(m)
    inline_prompt = None if has_reply else st.chat_input(CHAT_HINT, key="chat_box")
    prompt = bottom_prompt or inline_prompt
    if prompt:
        user_msg = {"role": "user", "content": prompt}
        history = list(st.session_state.messages)
        st.session_state.messages.append(user_msg)
        render(user_msg)
        with st.spinner("Working on it (hotel searches can take a minute the first time)..."):
            result = ta.handle_message(prompt, st.session_state.trip_state, history)
        reply = {"role": "assistant", "content": result["reply"], "tables": result["tables"],
                 "sources": result["sources"],
                 "meta": {k: result[k] for k in ("status", "details", "intents", "elapsed_s",
                                                 "llm_calls", "cache_hits", "number_check_passed")}}
        st.session_state.messages.append(reply)
        render(reply)
        st.rerun()      # refresh the sidebar and move the input to the bottom

# --------------------------------------------------------------------- map
@st.cache_data(show_spinner="Searching hotel prices (cached after the first run)...")
def load_hotels(month: int):
    check_in, nights, guests = ds.representative_stay(month)
    hotels = ds.get_hotels(check_in.isoformat(), nights, guests, ds.NO_BUDGET)
    return hotels, check_in.isoformat(), nights, guests


@st.cache_data(show_spinner="Ranking attractions and neighborhoods...")
def load_rankings(month: int, budget: int):
    hotels, *_ = load_hotels(month)
    in_budget = hotels[hotels["nightly_price"] <= budget]
    outlook = ds.get_outlook(month)
    return (ds.get_attractions(month, outlook, in_budget),
            ds.get_neighborhoods(month, outlook, in_budget, budget))


with tab_map:
    c1, c2 = st.columns(2)
    month = c1.selectbox("Travel month", list(range(1, 13)), index=6,
                         format_func=lambda m: calendar.month_name[m])
    budget = c2.slider("Nightly budget (USD)", 50, 600, 180, step=10)
    try:
        hotels, check_in, nights, guests = load_hotels(month)
        attractions, neighborhoods = load_rankings(month, budget)
    except Exception as exc:
        st.error(f"Couldn't load the map data: {type(exc).__name__}: {exc}")
        st.stop()

    in_budget = hotels[hotels["nightly_price"] <= budget]
    pts = pd.concat([
        in_budget[["latitude", "longitude"]].assign(color="#1f77b4", size=40),
        attractions.head(10)[["latitude", "longitude"]].assign(color="#2ca02c", size=90),
    ], ignore_index=True)
    if pts.empty:
        st.info("Nothing to show on the map for this month and budget.")
    else:
        st.map(pts, latitude="latitude", longitude="longitude", color="color", size="size")
    st.caption("Blue: hotels within budget. Green: top attractions. "
               "Map data \u00a9 OpenStreetMap contributors.")
    info = ds.price_info(hotels)
    st.caption(f"Hotel prices: Xotelo, {info['price_source']} prices retrieved "
               f"{info['retrieved_at']} ({info['price_age']} ago), for a sample stay of "
               f"{nights} nights from {check_in} for {guests} guests. {ds.GUEST_PRICING_NOTE}")
    if in_budget.empty:
        st.info("No hotel is within this budget for those dates.")

    st.subheader(f"Top 10 places to visit in {calendar.month_name[month]}")
    st.dataframe(attractions.head(10), hide_index=True)
    st.subheader(f"Top 5 neighborhoods in {calendar.month_name[month]}")
    st.dataframe(neighborhoods.head(5), hide_index=True)
    st.caption(ta.SRC_INCIDENTS + " " + ta.SRC_OSM)
    if ds.IS_MOCK:
        st.warning("MOCK DATA for: " + ", ".join(ds.MOCK_SOURCES) + ". Numbers are invented.")