"""
mock_services.py: MOCK stand-ins for Tasks 2, 4, 6 and 8, used only when the real
functions can't be imported (see data_sources.py). Numbers here are INVENTED and
exist so the assistant and web app can be developed and tested without the real data.
Return shapes follow the contract documented at the top of data_sources.py.
"""
import math
import random
from datetime import datetime, timedelta, timezone

import pandas as pd

NEIGH = {
    "Downtown": (47.607, -122.335), "Capitol Hill": (47.623, -122.318),
    "Belltown": (47.614, -122.345), "Queen Anne": (47.637, -122.357),
    "University District": (47.661, -122.313), "Fremont": (47.651, -122.350),
    "Ballard": (47.668, -122.384), "South Lake Union": (47.625, -122.336),
    "Pioneer Square": (47.600, -122.332), "International District": (47.598, -122.324),
    "West Seattle": (47.567, -122.386), "Georgetown": (47.548, -122.322),
    "Wallingford": (47.661, -122.336), "Green Lake": (47.680, -122.328),
    "Northgate": (47.708, -122.325), "Columbia City": (47.559, -122.286),
}
SITES = ["Booking.com", "Agoda", "Trip.com", "Hotel website"]
KINDS = ["museum", "gallery", "viewpoint", "park", "zoo", "aquarium", "attraction"]


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 6371.0088 * 2 * math.asin(math.sqrt(a))


def get_monthly_outlook(month):
    base = random.Random(7)
    rnd = random.Random(100 + month)
    rows, total = [], 0.0
    for n in NEIGH:
        annual = base.randint(120, 900)
        avg = round(annual * (1 + 0.25 * math.sin((month - 3) / 12 * 2 * math.pi)
                              + rnd.uniform(-0.1, 0.1)), 1)
        total += avg
        rows.append({"neighborhood": n, "monthly_avg": avg, "annual_avg": annual,
                     "seasonal_ratio": round(avg / annual, 2),
                     "persons_avg": round(avg * 0.3, 1), "property_avg": round(avg * 0.5, 1)})
    df = pd.DataFrame(rows)
    df["city_share_pct"] = (100 * df["monthly_avg"] / total).round(1)
    return df.drop(columns="annual_avg")


def search_hotels(check_in, nights, guests, budget):
    rnd = random.Random(11)
    stamp = (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat(timespec="seconds")
    rows = []
    for i in range(60):
        n = rnd.choice(list(NEIGH))
        lat, lon = NEIGH[n]
        base = rnd.randint(85, 330)
        prices = {s: round(base * rnd.uniform(0.92, 1.12)) for s in SITES[: rnd.randint(2, 4)]}
        site = min(prices, key=prices.get)
        rows.append({
            "hotel_id": f"mock{i:02d}", "name": f"Mock Hotel {i:02d}",
            "latitude": lat + rnd.uniform(-0.006, 0.006),
            "longitude": lon + rnd.uniform(-0.006, 0.006), "neighborhood": n,
            "prices_by_site": prices, "cheapest_site": site, "nightly_price": prices[site],
            "total_price": prices[site] * nights, "retrieved_at": stamp, "price_source": "live"})
    return pd.DataFrame(rows)


def get_nearby_hotels(hotel_id, hotels, radius_km=2.0):
    me = hotels[hotels["hotel_id"] == hotel_id].iloc[0]
    rows = []
    for _, h in hotels.iterrows():
        d = haversine_km(me.latitude, me.longitude, h.latitude, h.longitude)
        if h.hotel_id != hotel_id and d <= radius_km:
            rows.append({"hotel_id": h.hotel_id, "name": h["name"], "neighborhood": h.neighborhood,
                         "distance_km": round(d, 2), "cheapest_site": h.cheapest_site,
                         "nightly_price": h.nightly_price})
    cols = ["hotel_id", "name", "neighborhood", "distance_km", "cheapest_site", "nightly_price"]
    return pd.DataFrame(rows, columns=cols).sort_values("nightly_price").reset_index(drop=True)


def get_best_months():
    rnd = random.Random(5)
    rows = []
    for m in range(1, 13):
        temp = 54 - 12 * math.cos((m - 1) / 12 * 2 * math.pi)
        rows.append({"month": m, "avg_temp_f": round(temp, 1),
                     "temp_deviation": round(abs(temp - 70), 1),
                     "avg_incidents": rnd.randint(3800, 5200)})
    df = pd.DataFrame(rows)
    dn = (df.temp_deviation - df.temp_deviation.min()) / (df.temp_deviation.max() - df.temp_deviation.min())
    inn = (df.avg_incidents - df.avg_incidents.min()) / (df.avg_incidents.max() - df.avg_incidents.min())
    df["score"] = (100 * (1 - 0.6 * dn - 0.4 * inn)).round(1)
    df["rank"] = df["score"].rank(ascending=False, method="first").astype(int)
    return df.sort_values("rank").reset_index(drop=True)


def _attractions():
    rnd = random.Random(3)
    out = []
    for i in range(30):
        n = list(NEIGH)[i % len(NEIGH)]
        lat, lon = NEIGH[n]
        kind = KINDS[i % len(KINDS)]
        out.append({"attraction": f"Mock {kind.title()} {i + 1}", "category": kind,
                    "neighborhood": n, "latitude": lat + rnd.uniform(-0.004, 0.004),
                    "longitude": lon + rnd.uniform(-0.004, 0.004), "wikipedia": rnd.random() < 0.6})
    return out


def _norm(s):
    rng = s.max() - s.min()
    return (s - s.min()) / rng if rng else s * 0


def rank_attractions(month, outlook, hotels):
    inc = outlook.set_index("neighborhood")["monthly_avg"]
    rows = []
    for a in _attractions():
        near = [h for _, h in hotels.iterrows()
                if haversine_km(a["latitude"], a["longitude"], h.latitude, h.longitude) <= 1]
        prices = [h.nightly_price for h in near]
        rows.append({**a, "avg_monthly_incidents": inc.get(a["neighborhood"], float("nan")),
                     "hotels_within_1km": len(near),
                     "cheapest_nearby_price": min(prices) if prices else float("nan")})
    df = pd.DataFrame(rows)
    df["score"] = (100 * (0.4 * (1 - _norm(df.avg_monthly_incidents))
                          + 0.25 * _norm(df.hotels_within_1km.astype(float))
                          + 0.2 * (1 - _norm(df.cheapest_nearby_price.fillna(df.cheapest_nearby_price.max() or 0)))
                          + 0.15 * df.wikipedia.astype(float))).round(1)
    df = df.sort_values("score", ascending=False).reset_index(drop=True)
    df["rank"] = df.index + 1
    return df.head(10)


def rank_neighborhoods(month, outlook, hotels, budget):
    att = pd.DataFrame(_attractions())
    rows = []
    for _, o in outlook.iterrows():
        h = hotels[hotels["neighborhood"] == o.neighborhood] if len(hotels) else hotels
        rows.append({"neighborhood": o.neighborhood,
                     "n_attractions": int((att.neighborhood == o.neighborhood).sum()),
                     "avg_monthly_incidents": o.monthly_avg, "hotels_in_budget": len(h),
                     "median_price": float(h.nightly_price.median()) if len(h) else float("nan")})
    df = pd.DataFrame(rows)
    df["score"] = (100 * (0.35 * (1 - _norm(df.avg_monthly_incidents))
                          + 0.3 * _norm(df.n_attractions.astype(float))
                          + 0.2 * _norm(df.hotels_in_budget.astype(float))
                          + 0.15 * (1 - _norm(df.median_price.fillna(df.median_price.max() or 0))))).round(1)
    df = df.sort_values("score", ascending=False).reset_index(drop=True)
    df["rank"] = df.index + 1
    return df.head(5)