"""
data_sources.py: THE ONLY PLACE the Task 5 assistant and web app touch other tasks' code.

Everything below is an ASSUMPTION about what Tasks 2, 4, 6 and 8 return. If your real
functions differ, fix the alias maps / wrappers in THIS file and nothing else changes.

+------+-------------------------------------------------+--------------------------------------------+
| Task | Function imported (module candidates)           | Expected return                            |
+------+-------------------------------------------------+--------------------------------------------+
| T2   | get_monthly_outlook(month)                      | DataFrame, one row per neighborhood, with  |
|      |   analytics.neighborhood_outlook                | neighborhood, monthly_avg, city_share_pct, |
|      |                                                 | seasonal_ratio, persons_avg, property_avg  |
|      |                                                 | (or a dict {"most_incidents",              |
|      |                                                 | "largest_increase","fewest_incidents"}     |
|      |                                                 | of 5-row DataFrames with those columns)    |
| T4   | search_hotels(check_in, nights, guests, budget) | DataFrame: hotel_id, name, latitude,       |
|      |   travel.hotel_search                           | longitude, neighborhood, prices_by_site    |
|      |                                                 | (dict site -> nightly price), cheapest_site|
|      |                                                 | nightly_price, total_price, retrieved_at,  |
|      |                                                 | price_source ("live"/"cached")             |
| T4   | get_nearby_hotels(hotel_id, hotels, radius_km)  | DataFrame: hotel_id, name, neighborhood,   |
|      |   travel.hotel_search / travel.geospatial       | distance_km, cheapest_site, nightly_price  |
| T6   | get_best_months()                               | DataFrame: month, avg_temp_f,              |
|      |   analytics.best_months                         | temp_deviation, avg_incidents, score, rank |
| T8   | rank_attractions(month, outlook, hotels)        | DataFrame (best first): attraction,        |
|      |   travel.recommendations                        | category, neighborhood, latitude,          |
|      |                                                 | longitude, avg_monthly_incidents,          |
|      |                                                 | hotels_within_1km, cheapest_nearby_price,  |
|      |                                                 | wikipedia, score, rank                     |
| T8   | rank_neighborhoods(month, outlook, hotels,      | DataFrame (best first): neighborhood,      |
|      |   budget)  travel.recommendations               | n_attractions, avg_monthly_incidents,      |
|      |                                                 | hotels_in_budget, median_price, score, rank|
+------+-------------------------------------------------+--------------------------------------------+
`outlook` (T2's return value) is passed through untouched to the T8 functions.
If a function can't be imported, mock_services.py is used for that source and the app
shows a MOCK DATA warning (see SOURCE_STATUS). Set SAFESTAY_USE_MOCK=1 to force mocks.
"""
import importlib
import os
from datetime import date, datetime, timedelta, timezone
import sys
from pathlib import Path

import pandas as pd

import mock_services as _mock

PROJECT_ROOT = Path(__file__).resolve().parents[2]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

MAX_DAYS_AHEAD = 335      # Task 4: prices exist only for about 11 months ahead
NO_BUDGET = 10_000        # used when the user gave no budget (so nothing is filtered out)

# TODO(team): confirm against your Task 4 finding on how Xotelo handles guests.
GUEST_PRICING_NOTE = ("Prices come from Xotelo and are quoted per room for the dates; "
                      "the number of guests does not change the quoted price.")

# ----------------------------------------------------------------- importing
_SPEC = {   # key: (function name, [module candidates], mock function)
    "t2": ("get_monthly_outlook", ["src.analytics.neighborhood_outlook"], _mock.get_monthly_outlook),
    "t6": ("get_best_months", ["src.analytics.best_months"], _mock.get_best_months),
    "t4_search": ("search_hotels", ["src.travel.hotel_search"], _mock.search_hotels),
    "t4_nearby": ("get_nearby_hotels", ["src.travel.hotel_search", "src.travel.geospatial"],
                  _mock.get_nearby_hotels),
    "t8_attractions": ("rank_attractions", ["src.travel.recommendations"], _mock.rank_attractions),
    "t8_neighborhoods": ("rank_neighborhoods", ["src.travel.recommendations"],
                         _mock.rank_neighborhoods),
}
_fn, SOURCE_STATUS = {}, {}
for _key, (_name, _modules, _mock_fn) in _SPEC.items():
    _fn[_key], SOURCE_STATUS[_key] = _mock_fn, "mock (forced by SAFESTAY_USE_MOCK)"
    if os.getenv("SAFESTAY_USE_MOCK") == "1":
        continue
    _errors = []
    for _mod in _modules:
        try:
            _found = getattr(importlib.import_module(_mod, package=__package__), _name, None)
        except Exception as _exc:                       # missing module or error inside it
            _errors.append(f"{_mod}: {type(_exc).__name__}: {_exc}")
            continue
        if _found is not None:
            _fn[_key], SOURCE_STATUS[_key] = _found, "real"
            break
        _errors.append(f"{_mod} has no {_name}")
    else:
        SOURCE_STATUS[_key] = "mock (" + "; ".join(_errors) + ")"

MOCK_SOURCES = [k for k, v in SOURCE_STATUS.items() if v != "real"]
IS_MOCK = bool(MOCK_SOURCES)

# ------------------------------------------------------------ normalisation
_ALIASES = {
    "outlook": {"monthly_average": "monthly_avg", "avg_incidents": "monthly_avg",
                "city_share": "city_share_pct", "persons": "persons_avg",
                "property": "property_avg", "neighbourhood": "neighborhood", "avg_persons_incidents": "persons_avg", "avg_property_incidents": "property_avg"},
    "hotels": {"hotel_key": "hotel_id", "hotel": "name", "hotel_name": "name", "lat": "latitude",
               "lon": "longitude", "lng": "longitude", "price_per_night": "nightly_price",
               "cheapest_nightly_price": "nightly_price", "total": "total_price",
               "total_stay_price": "total_price", "neighbourhood": "neighborhood"},
    "nearby": {"hotel": "name", "hotel_name": "name", "distance": "distance_km",
               "price": "nightly_price", "cheapest_price": "nightly_price",
               "neighbourhood": "neighborhood"},
    "months": {"average_temperature": "avg_temp_f", "avg_temp": "avg_temp_f",
               "avg_incidents_per_month": "avg_incidents", "monthly_incidents": "avg_incidents"},
    "places": {"name": "attraction", "lat": "latitude", "lon": "longitude", "lng": "longitude",
               "avg_incidents": "avg_monthly_incidents", "hotels_1km": "hotels_within_1km",
               "cheapest_nearby_hotel_price": "cheapest_nearby_price",
               "neighbourhood": "neighborhood"},
    "hoods": {"neighbourhood": "neighborhood", "avg_incidents": "avg_monthly_incidents",
              "median_hotel_price": "median_price", "attractions": "n_attractions"},
}


def _rename(df, kind):
    df = pd.DataFrame(df).copy()
    df.columns = [str(c).strip() for c in df.columns]
    return df.rename(columns={k: v for k, v in _ALIASES[kind].items()
                              if k in df.columns and v not in df.columns})


# ------------------------------------------------------------------ Task 2
OUTLOOK_COLS = ["neighborhood", "monthly_avg", "city_share_pct", "seasonal_ratio",
                "persons_avg", "property_avg"]


def get_outlook(month: int):
    """T2 result, passed through untouched (T8 functions expect it as-is)."""
    return _fn["t2"](month)


def outlook_lists(outlook) -> dict:
    """The three 5-row lists of Task 2, as DataFrames with OUTLOOK_COLS (where present)."""
    def keep(df):
        return df[[c for c in OUTLOOK_COLS if c in df.columns]].reset_index(drop=True)

    if isinstance(outlook, dict):
        norm = {str(k).lower(): _rename(v, "outlook") for k, v in outlook.items()}

        def pick(*words):
            for k, v in norm.items():
                if any(w in k for w in words):
                    return keep(v)
            raise KeyError(f"outlook dict has no key containing {words}; keys: {list(norm)}")

        return {"most_incidents": pick("most"), "largest_increase": pick("increase", "seasonal"),
                "fewest_incidents": pick("fewest", "least")}
    df = _rename(outlook, "outlook")
    return {"most_incidents": keep(df.nlargest(5, "monthly_avg")),
            "largest_increase": keep(df.nlargest(5, "seasonal_ratio")),
            "fewest_incidents": keep(df.nsmallest(5, "monthly_avg"))}


# ------------------------------------------------------------------ Task 4
def get_hotels(check_in: str, nights: int, guests: int, budget) -> pd.DataFrame:
    df = _rename(_fn["t4_search"](check_in, nights, guests, budget), "hotels")
    if "hotel_id" not in df:
        df["hotel_id"] = df["name"]
    if "price_source" not in df:
        df["price_source"] = (df["from_cache"].map({True: "cached", False: "live"})
                              if "from_cache" in df else "live")
    if "prices_by_site" not in df:
        site_cols = [c for c in df.columns if c.startswith("price_")
                     and c not in ("price_source", "price_per_night")]
        df["prices_by_site"] = df.apply(
            lambda r: {c[6:]: r[c] for c in site_cols if pd.notna(r[c])}, axis=1)
    df["nightly_price"] = pd.to_numeric(df["nightly_price"], errors="coerce")
    return df.dropna(subset=["nightly_price"]).reset_index(drop=True)


def price_info(hotels: pd.DataFrame) -> dict:
    """Where the hotel prices came from and how old they are (oldest quote)."""
    source = "cached" if (hotels["price_source"] == "cached").any() else "live"
    ts = pd.to_datetime(hotels.get("retrieved_at"), utc=True, errors="coerce").min()
    if pd.isna(ts):
        return {"price_source": source, "retrieved_at": "unknown", "price_age": "unknown"}
    minutes = (datetime.now(timezone.utc) - ts).total_seconds() / 60
    if minutes < 1:
        age = "under 1 minute"
    elif minutes < 90:
        age = f"{round(minutes)} minutes"
    elif minutes < 48 * 60:
        age = f"{minutes / 60:.1f} hours"
    else:
        age = f"{minutes / 1440:.0f} days"
    return {"price_source": source, "retrieved_at": ts.strftime("%Y-%m-%d %H:%M UTC"),
            "price_age": age}


def get_nearby(hotel_id, hotels, radius_km: float = 2.0) -> pd.DataFrame:
    return _rename(_fn["t4_nearby"](hotel_id, hotels, radius_km), "nearby")


def representative_stay(month: int):
    """A sample (check_in, nights, guests) in `month`, used when the user gave no dates."""
    today = date.today()
    d = date(today.year, month, 10)
    if d <= today + timedelta(days=7):
        d = date(today.year + 1, month, 10)
    if (d - today).days > MAX_DAYS_AHEAD:
        d = date(d.year, month, 1)
    return d, 3, 2


# ------------------------------------------------------------------ Task 6
def get_best_months_df() -> pd.DataFrame:
    df = _rename(_fn["t6"](), "months")
    if "rank" not in df:
        df["rank"] = df["score"].rank(ascending=False, method="first").astype(int)
    import calendar
    df["month_name"] = df["month"].astype(int).map(lambda m: calendar.month_name[m])
    return df.sort_values("rank").reset_index(drop=True)


# ------------------------------------------------------------------ Task 8
def get_attractions(month, outlook, hotels) -> pd.DataFrame:
    return _rename(_fn["t8_attractions"](month, outlook, hotels), "places")


def get_neighborhoods(month, outlook, hotels, budget) -> pd.DataFrame:
    return _rename(_fn["t8_neighborhoods"](month, outlook, hotels, budget), "hoods")