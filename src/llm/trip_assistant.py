"""
trip_assistant.py: the Task 5 brain (no Streamlit in here, so Task 7 can call it directly).

    extract_trip_details(message, context)  -> raw JSON dict from the main LLM (Groq)
    validate_trip_details(raw, ...)         -> checked/merged details + what is missing
    handle_message(message, state, history) -> one full turn (extract, validate, ask / decline /
                                               run Tasks 2,4,6,8, write answer, number check)
    save_transcript(messages, label)        -> appends a conversation to t5_transcripts.md

Python (not the LLM) decides required fields, validates dates and numbers, calls the task
code and verifies every number in the final answer. The LLM only (1) turns text into JSON
and (2) words an answer from the data it is given.

Data from Tasks 2/4/6/8 arrives ONLY through data_sources.py (see its header).
"""
import json
import re
import time
from datetime import date

import pandas as pd

import data_sources as ds
from llm_clients import OUTPUTS_DIR, STATS, LLMError, call_llm, call_llm_json_meta
from number_check import validate_numbers

INTENTS = ["hotel_search", "nearby_hotels", "compare_sites", "outlook", "best_month",
           "attractions", "neighborhoods", "out_of_scope"]
_STAY = ["check_in", "nights", "guests", "max_price_per_night"]
REQUIRED = {  # fields that must be known before a request can be answered
    "hotel_search": _STAY, "nearby_hotels": _STAY, "compare_sites": ["check_in", "nights"],
    "outlook": ["month"], "best_month": [], "attractions": ["month"],
    "neighborhoods": ["month", "max_price_per_night"],
}
FIELD_ORDER = ["check_in", "nights", "guests", "max_price_per_night", "month"]
FIELD_ASK = {"check_in": "your check-in date", "nights": "how many nights you're staying",
             "guests": "how many guests", "max_price_per_night": "your budget per night",
             "month": "which month you're visiting"}
HELP_TEXT = ("I can help plan a Seattle trip: find and compare hotel prices (I can't make "
             "bookings), show which neighborhoods had more reported incidents in a month, "
             "suggest the best month to visit, and recommend places to visit and "
             "neighborhoods to explore. What would you like to know?")

EXTRACT_SYSTEM = """You turn a traveler's message into JSON for a Seattle trip-planning assistant.
Reply with ONE JSON object and nothing else. Use null for anything not stated or too vague; never guess.

{"in_scope": true|false,
 "intents": [one or more of: "hotel_search","nearby_hotels","compare_sites","outlook","best_month","attractions","neighborhoods","out_of_scope"],
 "city": string|null,
 "check_in": "YYYY-MM-DD"|null,
 "nights": integer|null,
 "guests": integer|null,
 "max_price_per_night": number|null,
 "month": integer 1-12|null,
 "preferences": [short lowercase strings, e.g. "museums"],
 "hotel_name": string|null,
 "unclear_fields": [names of fields the user mentioned but too vaguely to use]}

Intents:
- hotel_search: find/compare hotel prices, cheapest hotel. Requests to "book" a hotel are hotel_search (we only search).
- nearby_hotels: wants cheaper/alternative hotels near a hotel.
- compare_sites: compare prices across booking sites (Booking.com, Agoda, ...).
- outlook: reported incidents by neighborhood in a month; which areas had more/fewer; which rose most.
- best_month: when is the best time/month to visit.
- attractions: places to visit, things to see, museums, parks, viewpoints.
- neighborhoods: which neighborhood to stay in or explore.
- out_of_scope: anything else (other topics, requests unrelated to trip planning). Then in_scope is false.
Several intents may apply to one message.

Rules:
- city: the city named in the message, exactly as written, even if it is not Seattle; null if none. Neighborhoods are not cities.
- Only output values stated in the NEW message; the code merges them with earlier details. But "intents" must be the complete list the user now wants: if the new message just answers the assistant's last question, repeat the pending intents.
- check_in: only for a specific day ("July 10", "next Friday", "tomorrow"), using today's date given below; an explicit date without a year means its next occurrence. Vague phrases ("next weekend", "next month", "sometime in July") -> check_in null and put "check_in" in unclear_fields.
- nights: "three nights" -> 3; "a week" -> 7; otherwise null. guests: total people ("two adults" -> 2, "just me" -> 1).
- max_price_per_night: USD per night. A total-trip budget is too vague: null and add "max_price_per_night" to unclear_fields.
- month: the month the user says they travel or ask about; null if none.
- preferences: interests like museums, parks, viewpoints, zoos; [] if none.

Example. Message: "I'm visiting Seattle for three nights starting July 10, 2027, with two guests and a budget of $180 per night. I want to visit museums."
{"in_scope": true, "intents": ["hotel_search","attractions"], "city": "Seattle", "check_in": "2027-07-10", "nights": 3, "guests": 2, "max_price_per_night": 180, "month": 7, "preferences": ["museums"], "hotel_name": null, "unclear_fields": []}"""

ANSWER_SYSTEM = """You are SafeStay Seattle, a trip-planning assistant. Answer the traveler in under 170 words using ONLY the DATA provided.
Rules:
1. Every number you write must appear in DATA or in the trip details. Never calculate, estimate or round numbers yourself, and never add counts. If a figure is not in DATA, leave it out.
2. Say "reported incidents". Never call a place dangerous, unsafe or safe. Reported incidents are not the same as risk to a visitor, and busy areas report more incidents because more people pass through. Describe areas neutrally.
3. When you mention hotel prices, say whether they are live or cached and when they were retrieved (see the notes).
4. You can only search and compare prices; you cannot book. If the user asked to book, say so briefly.
5. If DATA shows no matching hotel or place, say so plainly. If a note says a preference could not be applied, say so.
6. Plain prose or short bullets. No tables, no headings."""

RISKY = re.compile(r"\b(dangerous|unsafe|safest|safer|safe|crime-ridden|sketchy|high-crime|low-crime)\b", re.I)

TITLES = {
    "cheapest_hotel_in_budget": "Cheapest hotel within budget",
    "cheapest_hotel_outside_top5_incident_neighborhoods":
        "Cheapest hotel within budget outside the 5 neighborhoods with the most reported incidents",
    "five_cheapest_hotels_in_budget": "Five cheapest hotels within budget",
    "selected_hotel": "Selected hotel",
    "nearby_hotels_within_2km": "Other hotels within 2 km (cheapest first)",
    "site_price_comparison": "Nightly price by booking site (cheapest hotels)",
    "most_reported_incidents": "Most reported incidents (monthly average)",
    "largest_seasonal_increase": "Largest seasonal increase",
    "fewest_reported_incidents": "Fewest reported incidents",
    "best_months_top3": "Top 3 months to visit",
    "top_attractions": "Top attractions",
    "top_neighborhoods": "Top neighborhoods",
}
HOTEL_COLS = ["name", "neighborhood", "cheapest_site", "nightly_price", "total_price"]
SRC_INCIDENTS = ("Reported-incident figures: Seattle Police Department incident reports "
                 "(Seattle Open Data), Jan 2022 to Dec 2024, aggregated by Spark in Task 1; "
                 "monthly outlook from Task 2.")
SRC_OSM = ("Attractions: \u00a9 OpenStreetMap contributors (Overpass API); neighborhoods from "
           "SPD micro-community policing plan boundaries; ranking from Task 8.")
SRC_TEMPS = ("Best month: city_temperature.csv (2020-2024) combined with Task 1 incident "
             "totals (2022-2024); scoring rule from Task 6.")


# ------------------------------------------------------------ extraction
def extract_trip_details(message: str, context: dict, today: date | None = None) -> dict:
    """LLM -> raw JSON dict. context = {"details", "intents", "history"}."""
    today = today or date.today()
    hist = "\n".join(f"{m['role'].capitalize()}: {str(m['content'])[:300]}"
                     for m in context.get("history", [])[-6:])
    user = (f"Today's date: {today.isoformat()} ({today.strftime('%A')})\n"
            f"Details collected so far (JSON): {json.dumps(context.get('details', {}))}\n"
            f"Intents pending from the previous turn (JSON): {json.dumps(context.get('intents', []))}\n"
            f"Recent conversation:\n{hist or '(none)'}\n\nNew user message:\n{message}")
    return call_llm_json_meta(EXTRACT_SYSTEM, user, "groq", temperature=0.0)["parsed"]


def _num(v):
    if v is None or isinstance(v, bool):
        return None
    m = re.search(r"\d+(?:\.\d+)?", str(v).replace(",", ""))
    return float(m.group()) if m else None


def _int(v):
    n = _num(v)
    return int(n) if n is not None and n == int(n) else None


def validate_trip_details(raw, previous: dict, pending: list, today: date) -> dict:
    """Check the LLM's JSON in code. Returns details (merged), intents, problems, missing, decline."""
    res = {"details": dict(previous), "intents": [], "problems": [], "missing": [], "decline": None}
    if not isinstance(raw, dict):
        res["problems"].append("Sorry, I couldn't understand that. Could you rephrase?")
        res["intents"] = list(pending)
        return res

    city = raw.get("city")
    if isinstance(city, str) and city.strip():
        base = re.split(r"[,(]", city)[0].strip().lower()
        if "seattle" not in base:
            res["decline"] = (f"I can only help with trip planning for Seattle, so I can't help "
                              f"with {city.strip()}. " + HELP_TEXT)
            return res
    intents = [i for i in (raw.get("intents") or []) if i in INTENTS]
    if raw.get("in_scope") is False or intents == ["out_of_scope"]:
        res["decline"] = "That's outside what I can help with. " + HELP_TEXT
        return res
    intents = [i for i in intents if i != "out_of_scope"] or list(pending)
    res["intents"] = intents

    d = res["details"]
    d["city"] = "Seattle"          # the only supported city; assumed when not stated
    problems = res["problems"]

    ci = raw.get("check_in")
    if ci is not None:
        try:
            when = date.fromisoformat(str(ci)[:10])
        except ValueError:
            problems.append(f"I couldn't read the date '{ci}'. Please give a specific day, "
                            "like July 10, 2027.")
        else:
            if when <= today:
                problems.append("That check-in date is in the past.")
            elif (when - today).days > ds.MAX_DAYS_AHEAD:
                problems.append("That date is too far ahead; hotel prices only exist for stays "
                                "within about 11 months.")
            else:
                d["check_in"] = when.isoformat()
    for field, lo, hi in (("nights", 1, 30), ("guests", 1, 10)):
        if raw.get(field) is not None:
            n = _int(raw[field])
            if n is not None and lo <= n <= hi:
                d[field] = n
            else:
                problems.append(f"I can't use '{raw[field]}' for {field} (I need a whole number "
                                f"from {lo} to {hi}).")
    if raw.get("max_price_per_night") is not None:
        b = _num(raw["max_price_per_night"])
        if b is not None and 0 < b <= 5000:
            d["max_price_per_night"] = int(b) if b == int(b) else b
        else:
            problems.append("I couldn't use that budget; please give a nightly amount in USD.")
    if raw.get("month") is not None:
        m = _int(raw["month"])
        if m is not None and 1 <= m <= 12:
            d["month"] = m
        else:
            problems.append("I couldn't tell which month you mean.")
    prefs = [str(p).strip().lower() for p in (raw.get("preferences") or []) if str(p).strip()]
    if prefs:
        d["preferences"] = list(dict.fromkeys(prefs))
    if raw.get("hotel_name"):
        d["hotel_name"] = str(raw["hotel_name"]).strip()
    for f in raw.get("unclear_fields") or []:
        if f in FIELD_ORDER and raw.get(f) is None:
            d[f] = None
            problems.append(f"I wasn't sure about {FIELD_ASK[f]}; could you be more specific?")
    # A check-in given in THIS message decides the month; otherwise an explicitly stated
    # month wins; a remembered check-in only fills in a month that is still unknown.
    if ci is not None and d.get("check_in"):
        d["month"] = date.fromisoformat(d["check_in"]).month
    elif d.get("month") is None and d.get("check_in"):
        d["month"] = date.fromisoformat(d["check_in"]).month

    needed = {f for i in intents for f in REQUIRED[i]}
    res["missing"] = [f for f in FIELD_ORDER if f in needed and d.get(f) is None]
    return res


def _join(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _follow_up(problems, missing):
    parts = list(problems)
    if missing:
        parts.append("To do that I still need " + _join([FIELD_ASK[f] for f in missing]) + ".")
        if "check_in" in missing:
            parts.append("(Hotel prices are only available for stays within about 11 months.)")
    return " ".join(parts)


# -------------------------------------------------------------- services
def _gather(intents, d):
    """Run Tasks 2/4/6/8 as needed. Returns tables (name->DataFrame), notes, sources, hotel_info."""
    tables, notes, sources = {}, {}, []
    month, budget = d.get("month"), d.get("max_price_per_night")
    want = set(intents)
    outlook = lists = hotels = info = in_budget = None

    if want & {"outlook", "hotel_search", "nearby_hotels", "attractions", "neighborhoods"}:
        outlook = ds.get_outlook(month)
        lists = ds.outlook_lists(outlook)
        sources.append(SRC_INCIDENTS)
    if want & {"hotel_search", "nearby_hotels", "compare_sites", "attractions", "neighborhoods"}:
        if d.get("check_in"):
            stay = (d["check_in"], d.get("nights") or 3, d.get("guests") or 2)
        else:
            ci, n, g = ds.representative_stay(month)
            stay = (ci.isoformat(), n, g)
            notes["hotel_prices_are_for_a_sample_stay"] = f"check-in {stay[0]}, {stay[1]} nights"
        hotels = ds.get_hotels(stay[0], stay[1], stay[2], ds.NO_BUDGET)
        info = ds.price_info(hotels)
        in_budget = hotels[hotels["nightly_price"] <= (budget or ds.NO_BUDGET)] \
            .sort_values("nightly_price").reset_index(drop=True)
        notes.update(info, guest_pricing=ds.GUEST_PRICING_NOTE, hotels_searched=len(hotels),
                     hotels_within_budget=len(in_budget))
        sources.append(f"Hotel prices: Xotelo API, {info['price_source']} prices retrieved "
                       f"{info['retrieved_at']} ({info['price_age']} ago). {ds.GUEST_PRICING_NOTE}")

    def hotel_view(df):
        return df[[c for c in HOTEL_COLS if c in df.columns]].reset_index(drop=True)

    if "outlook" in want:
        tables["most_reported_incidents"] = lists["most_incidents"]
        tables["largest_seasonal_increase"] = lists["largest_increase"]
        tables["fewest_reported_incidents"] = lists["fewest_incidents"]
    if "hotel_search" in want:
        top5 = set(lists["most_incidents"]["neighborhood"])
        calm = in_budget[~in_budget["neighborhood"].isin(top5)]
        tables["cheapest_hotel_in_budget"] = hotel_view(in_budget.head(1))
        tables["cheapest_hotel_outside_top5_incident_neighborhoods"] = hotel_view(calm.head(1))
        tables["five_cheapest_hotels_in_budget"] = hotel_view(in_budget.head(5))
    if "nearby_hotels" in want and len(in_budget):
        target = in_budget.iloc[0]
        if d.get("hotel_name"):
            hit = hotels[hotels["name"].str.contains(d["hotel_name"], case=False, regex=False)]
            if len(hit):
                target = hit.iloc[0]
        nb = ds.get_nearby(target["hotel_id"], hotels, 2.0)
        if budget:
            nb = nb[nb["nightly_price"] <= budget]
        tables["selected_hotel"] = hotel_view(pd.DataFrame([target]))
        tables["nearby_hotels_within_2km"] = nb.head(10).reset_index(drop=True)
    if "compare_sites" in want:
        rows = [{"hotel": h["name"], "booking_site": s, "nightly_price": p}
                for _, h in in_budget.head(3).iterrows()
                for s, p in (h.get("prices_by_site") or {}).items()]
        tables["site_price_comparison"] = pd.DataFrame(
            rows, columns=["hotel", "booking_site", "nightly_price"])
    if "best_month" in want:
        bm = ds.get_best_months_df().head(3)
        cols = ["month_name", "avg_temp_f", "temp_deviation", "avg_incidents", "score", "rank"]
        tables["best_months_top3"] = bm[[c for c in cols if c in bm.columns]]
        notes["scoring_note"] = ("Higher score = more favorable by this team's criteria "
                                 "(closeness to 70 F and fewer reported incidents), not an "
                                 "objective measure of safety.")
        sources.append(SRC_TEMPS)
    if "attractions" in want:
        attr = ds.get_attractions(month, outlook, in_budget)
        prefs = d.get("preferences") or []
        if prefs and "category" in attr.columns:
            cats = attr["category"].astype(str).str.lower()
            mask = cats.apply(lambda c: any(p.rstrip("s") in c or c in p for p in prefs))
            if mask.any():
                attr, notes["preference_filter"] = attr[mask], "applied: " + ", ".join(prefs)
            else:
                notes["preference_filter"] = ("could not be applied: no top-ranked place matched "
                                              + ", ".join(prefs) + "; showing the unfiltered ranking")
        elif prefs:
            notes["preference_filter"] = "could not be applied: the ranking has no category column"
        tables["top_attractions"] = attr.head(10).reset_index(drop=True)
        sources.append(SRC_OSM)
    if "neighborhoods" in want:
        tables["top_neighborhoods"] = ds.get_neighborhoods(month, outlook, in_budget, budget) \
            .head(5).reset_index(drop=True)
        sources.append(SRC_OSM)
    if ds.mock_report():
        sources.insert(0, "MOCK DATA in use for: " + "; ".join(ds.mock_report())
                       + ". Numbers are invented for development.")
    return tables, notes, list(dict.fromkeys(sources))


def _facts_text(tables, notes):
    parts = [f"### {name}\n{df.round(2).to_csv(index=False)}" for name, df in tables.items()]
    parts.append("### notes\n" + json.dumps(notes, default=str))
    return "\n".join(parts)


def _write_answer(message, details, facts, extra_allowed):
    """Draft with the main LLM, verify numbers + wording; one retry. -> (text|None, bad)"""
    user = (f"User request: {message}\nTrip details (JSON): {json.dumps(details)}\n\n"
            f"DATA (the only source of numbers):\n{facts}")
    source = facts + "\n" + json.dumps(details) + "\nData years: 2022 2023 2024; temperatures 2020-2024"
    reminder, bad = "", []
    for _ in range(2):
        text = call_llm(ANSWER_SYSTEM, user + reminder, "groq", temperature=0.0).strip()
        ok, bad = validate_numbers(text, source, extra_allowed)
        risky = RISKY.search(text)
        if ok and not risky:
            return text, []
        why = []
        if bad:
            why.append(f"these numbers are not in DATA: {', '.join(bad)}")
        if risky:
            why.append(f"you used the word '{risky.group()}'")
        reminder = "\n\nYour previous answer was rejected (" + "; ".join(why) + "). Rewrite it " \
                   "following the rules, using only numbers that appear in DATA."
    return None, bad


# -------------------------------------------------------------- one turn
def handle_message(message: str, state: dict, history: list | None = None,
                   today: date | None = None) -> dict:
    """
    state = {"details": {...}, "intents": [...]} lives in st.session_state and is updated here.
    Returns dict: status (answered | follow_up | declined | fallback_tables | service_error |
    error), reply, tables [(title, df)], sources, details, intents, number_check_passed,
    unsupported_numbers, elapsed_s, llm_calls, cache_hits.
    """
    t0, calls0, hits0 = time.perf_counter(), STATS["api_calls"], STATS["cache_hits"]
    today = today or date.today()
    state.setdefault("details", {})
    state.setdefault("intents", [])

    def finish(status, reply, **extra):
        return {"status": status, "reply": reply, "tables": extra.pop("tables", []),
                "sources": extra.pop("sources", []), "details": dict(state["details"]),
                "intents": list(state["intents"]), "number_check_passed": extra.pop("ok", None),
                "unsupported_numbers": extra.pop("bad", []),
                "elapsed_s": round(time.perf_counter() - t0, 2),
                "llm_calls": STATS["api_calls"] - calls0, "cache_hits": STATS["cache_hits"] - hits0}

    try:
        raw = extract_trip_details(message, {"details": state["details"],
                                             "intents": state["intents"],
                                             "history": history or []}, today)
    except (LLMError, ValueError) as exc:
        return finish("error", f"The language model isn't available right now ({exc}). "
                               "Please try again in a moment.")
    v = validate_trip_details(raw, state["details"], state["intents"], today)
    if v["decline"]:
        return finish("declined", v["decline"])
    state["details"], state["intents"] = v["details"], v["intents"]
    if not v["intents"]:
        return finish("follow_up", " ".join(v["problems"] + [HELP_TEXT]))
    if v["problems"] or v["missing"]:
        return finish("follow_up", _follow_up(v["problems"], v["missing"]))

    try:
        tables, notes, sources = _gather(v["intents"], state["details"])
    except Exception as exc:                                    # hotel API down with no cache, etc.
        return finish("service_error", f"I couldn't retrieve the data for that "
                                       f"({type(exc).__name__}: {exc}). Please try again.")
    shown = [(TITLES.get(k, k), df) for k, df in tables.items()]
    extra = [len(df) for df in tables.values()] + [1, 2]        # row counts; 1 km / 2 km radii
    try:
        text, bad = _write_answer(message, state["details"], _facts_text(tables, notes), extra)
    except LLMError:
        text, bad = None, []
    state["intents"] = []                                       # request completed
    if text is None:
        return finish("fallback_tables",
                      "I couldn't produce a summary I could fully verify against the data, so "
                      "here are the tables instead.", tables=shown, sources=sources, ok=False, bad=bad)
    return finish("answered", text, tables=shown, sources=sources, ok=True)


# ------------------------------------------------------------ transcripts
def save_transcript(messages: list, label: str, path=None) -> str:
    """Append a conversation to t5_transcripts.md; returns the file path."""
    path = path or (OUTPUTS_DIR / "t5_transcripts.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text() if path.exists() else "# Task 5 transcripts\n\n"
    n = existing.count("## Conversation") + 1
    lines = [f"## Conversation {n}: {label}", ""]
    for m in messages:
        if m["role"] == "user":
            lines += [f"**User:** {m['content']}", ""]
            continue
        lines += [f"**Assistant:** {m['content']}", ""]
        for title, df in m.get("tables", []):
            lines += [f"_{title}_", "```csv", df.round(2).to_csv(index=False).strip(), "```", ""]
        meta = m.get("meta", {})
        if meta:
            lines += [f"_status: {meta.get('status')}; details: {json.dumps(meta.get('details', {}))}_", ""]
    path.write_text(existing.rstrip() + "\n\n" + "\n".join(lines) + "\n")
    return str(path)