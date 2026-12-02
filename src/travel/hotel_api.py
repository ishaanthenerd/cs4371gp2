import requests
import pandas as pd
import json
import time
import hashlib
import math

from pathlib import Path
from datetime import datetime, timezone, timedelta, date

BASE_URL = "https://data.xotelo.com/api"
SEATTLE_KEY = "g60878"

PROJECT_DIR = Path(__file__).resolve().parent[1]
CACHE_DIR = PROJECT_DIR / "cache" / "hotels"
OUTPUT_DIR = PROJECT_DIR / "outputs"

CACHE_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


class APIError(RuntimeError):
    """An unavailable service or invalid service response."""


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding='utf-8')


def validate_xotelo(data, field):
    if (not isinstance(data, dict) or data.get('error') or
            not isinstance(data.get('result'), dict) or
            not isinstance(data['result'].get(field), list)):
        raise APIError('Invalid hotel API response')


def get_response(url, params, cache_dir, validator, refresh=False, offline=False):
    """Validated responses with dated cache fallback, including legacy hotel caches."""
    if refresh and offline:
        raise ValueError('Cannot refresh in offline mode.')
    endpoint = url.rstrip('/').rsplit('/', 1)[-1]
    digest = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()
    cache_path = Path(cache_dir) / f'{endpoint}_{digest}.json'
    # Earlier runs from the repository root saved hotel responses there.
    legacy_path = PROJECT_DIR.parents[1] / 'cache/hotels' / cache_path.name
    read_path = (legacy_path if Path(cache_dir) == CACHE_DIR and
                 not cache_path.exists() and legacy_path.exists() else cache_path)

    def cached(source='cached', error=None):
        try:
            saved = json.loads(read_path.read_text(encoding='utf-8'))
            validator(saved['response'])
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(saved['retrieved_at'])).total_seconds()/3600
            return saved['response'], {'retrieved_at': saved['retrieved_at'],
                'data_source': source, 'cache_age_hours': max(0, age), 'service_error': error}
        except (OSError, ValueError, KeyError, TypeError, APIError) as exc:
            raise APIError(f'No usable matching cache: {cache_path.name}') from exc

    if not refresh and read_path.exists():
        try:
            return cached()
        except APIError:
            if offline:
                raise
    if offline:
        return cached()
    try:
        response = requests.get(url, params=params, timeout=60)
        response.raise_for_status()
        data = response.json()
        validator(data)
    except (requests.RequestException, ValueError, KeyError, TypeError, APIError) as exc:
        write_json(Path(cache_dir)/'failures'/f'{endpoint}_{digest}.json',
                   {'url': url, 'parameters': params, 'error': str(exc),
                    'retrieved_at': datetime.now(timezone.utc).isoformat()})
        try:
            return cached('cached_fallback', str(exc))
        except APIError:
            raise APIError(f'{endpoint} request failed: {exc}') from exc
    finally:
        time.sleep(1)
    stamp = datetime.now(timezone.utc).isoformat()
    write_json(cache_path, {'endpoint': endpoint, 'parameters': params,
                          'retrieved_at': stamp, 'response': data})
    return data, {'retrieved_at': stamp, 'data_source': 'live',
                  'cache_age_hours': 0.0, 'service_error': None}


def validate_stay(check_in, nights, guests, today=None):
    today = today or date.today()
    start = date.fromisoformat(check_in)
    for value in (nights, guests):
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ValueError('Nights and guests must be positive integers.')
    end = start + timedelta(days=nights)
    if start <= today or end > today + timedelta(days=335):
        raise ValueError('Stay must be in the future and within about 11 months.')
    return end.isoformat()


def iter_hotels(offline=False):
    offset, seen = 0, set()
    while True:
        data, meta = get_response(f'{BASE_URL}/list',
            {'location_key': SEATTLE_KEY, 'limit': 100, 'offset': offset},
            CACHE_DIR, lambda d: validate_xotelo(d, 'list'), offline=offline)
        listings = data['result']['list']
        if not listings:
            return
        for hotel in listings:
            geo = hotel.get('geo') or {}
            lat, lon, key = geo.get('latitude'), geo.get('longitude'), hotel.get('key')
            if (hotel.get('accommodation_type') != 'Hotel' or not key or key in seen or
                    not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)) or
                    not -90 <= lat <= 90 or not -180 <= lon <= 180):
                continue
            seen.add(key)
            yield {'hotel_key': key, 'hotel_name': hotel.get('name', key),
                   'latitude': lat, 'longitude': lon,
                   'listing_service_error': meta['service_error']}
        offset += len(listings)
        if offset >= data['result'].get('total_count', offset):
            return


def summarize_rates(rates, nights):
    result, valid = {}, []
    for rate in rates:
        name, price = rate.get('name'), rate.get('rate')
        if not name:
            continue
        column = f'price_{name}'
        result.setdefault(column, None)
        if (isinstance(price, (int, float)) and not isinstance(price, bool)
                and math.isfinite(price) and price > 0):
            result[column] = min(result[column], price) if result[column] is not None else price
            valid.append(rate)
    cheapest = min(valid, key=lambda r: r['rate']) if valid else None
    result.update({'cheapest_site': cheapest['name'] if cheapest else None,
                   'cheapest_nightly_price': cheapest['rate'] if cheapest else None,
                   'total_price': round(cheapest['rate']*nights, 2) if cheapest else None,
                   'cheapest_tax_reported': cheapest.get('tax') if cheapest else None,
                   'price_status': 'available' if cheapest else 'unavailable'})
    return result

# ------------------------------------------
# 1. API REQUESTS AND DISK CACHING
# ------------------------------------------

def fetch_api(endpoint, params, refresh=False):

    # Generate a unique cache key based on the request
    request_key = json.dumps(
        params, sort_keys=True
    )

    cache_id = hashlib.sha256(
        request_key.encode()
    ).hexdigest()

    cache_file = CACHE_DIR / f"{endpoint}_{cache_id}.json"

    def read_cache():
        cached = json.loads(
            cache_file.read_text(encoding="utf-8")
        )
        return cached["response"], cached["retrieved_at"], "cached"

    # Reuse an existing response
    if cache_file.exists() and not refresh:
        return read_cache()

    try:
        response = requests.get(
            f"{BASE_URL}/{endpoint}",
            params=params,
            timeout=60
        )

        response.raise_for_status()

        data = response.json()

        if data.get("error"):
            raise RuntimeError(data["error"])

        if not isinstance(data.get("result"), dict):
            raise RuntimeError("Invalid API response")

        retrieved_at = datetime.now(
            timezone.utc
        ).isoformat()

        cached_data = {
            "endpoint": endpoint,
            "parameters": params,
            "retrieved_at": retrieved_at,
            "response": data
        }

        cache_file.write_text(
            json.dumps(cached_data, indent=4),
            encoding="utf-8"
        )

        return data, retrieved_at, "live"

    except (
        requests.RequestException,
        ValueError,
        RuntimeError
    ) as error:

        print(f"API error: {error}")

        # Use matching saved prices if the API fails
        if cache_file.exists():
            print("Falling back to cached data.")
            return read_cache()

        raise

    finally:
        # Required by the assignment
        time.sleep(1)

# ------------------------------------------
# 2. RETRIEVE SEATTLE HOTELS
# ------------------------------------------

def get_hotels(count=50):

    hotels = []
    seen = set()
    offset = 0

    while len(hotels) < count:

        data, _, _ = fetch_api(
            "list",
            {
                "location_key": SEATTLE_KEY,
                "limit": 100,
                "offset": offset
            }
        )

        result = data["result"]
        listings = result["list"]

        if not listings:
            break

        for hotel in listings:

            geo = hotel.get("geo") or {}

            latitude = geo.get("latitude")
            longitude = geo.get("longitude")
            hotel_key = hotel.get("key")

            if hotel.get("accommodation_type") != "Hotel":
                continue

            if not hotel_key or hotel_key in seen:
                continue

            if not isinstance(latitude, (int, float)):
                continue

            if not isinstance(longitude, (int, float)):
                continue

            if not (-90 <= latitude <= 90):
                continue

            if not (-180 <= longitude <= 180):
                continue

            seen.add(hotel_key)

            hotels.append({
                "hotel_key": hotel_key,
                "hotel_name": hotel["name"],
                "latitude": latitude,
                "longitude": longitude,
                "rating": hotel.get(
                    "review_summary", {}
                ).get("rating"),
                "url": hotel.get("url")
            })

            if len(hotels) >= count:
                break

        offset += len(listings)

        if offset >= result["total_count"]:
            break

    print(f"Retrieved {len(hotels)} valid hotels.")

    return hotels

# ------------------------------------------
# 3. RETRIEVE INDIVIDUAL HOTEL PRICES
# ------------------------------------------

def get_hotel_rates(hotel_key, check_in, nights, guests=2, rooms=1,
                    refresh=False, offline=False):
    check_out = validate_stay(check_in, nights, guests)
    if not isinstance(rooms, int) or isinstance(rooms, bool) or rooms <= 0:
        raise ValueError('Rooms must be a positive integer.')

    def validate(data):
        validate_xotelo(data, 'rates')
        result = data['result']
        if (result.get('chk_in') != check_in or result.get('chk_out') != check_out
                or result.get('currency') != 'USD'):
            raise APIError('Unexpected rate response.')

    data, meta = get_response(f'{BASE_URL}/rates',
        {'hotel_key': hotel_key, 'chk_in': check_in, 'chk_out': check_out,
         'currency': 'USD', 'adults': guests, 'rooms': rooms},
        CACHE_DIR, validate, refresh=refresh, offline=offline)
    return {'check_in': check_in, 'check_out': check_out, 'nights': nights,
            'guests': guests, 'rooms': rooms, 'currency': 'USD',
            'api_timestamp': data.get('timestamp'), **meta,
            'rates': data['result']['rates']}


# ------------------------------------------
# 4. PROCESS ALL HOTEL PRICES
# ------------------------------------------

def search_hotels(
    check_in,
    nights,
    guests=2,
    budget=200,
    hotel_count=50,
    refresh=False
):

    hotels = get_hotels(hotel_count)
    results = []

    for index, hotel in enumerate(hotels, start=1):

        print(
            f"[{index}/{len(hotels)}] "
            f"{hotel['hotel_name']}"
        )

        row = hotel.copy()

        try:
            price_data = get_hotel_rates(
                hotel["hotel_key"],
                check_in,
                nights,
                guests,
                refresh=refresh
            )

        except (
            requests.RequestException,
            RuntimeError,
            ValueError
        ) as error:

            row["price_status"] = "unavailable"
            row["price_error"] = str(error)
            results.append(row)
            continue

        rates = price_data.pop("rates")

        row.update(price_data)

        # Create a separate column for every booking site
        for rate in rates:

            provider = rate["name"]

            column = f"price_{provider}"

            # Keep the cheapest offer if a site appears twice
            previous = row.get(column, float("inf"))
            row[column] = min(previous, rate["rate"])

        if rates:

            cheapest = min(
                rates,
                key=lambda rate: rate["rate"]
            )

            nightly_price = cheapest["rate"]

            row["cheapest_site"] = cheapest["name"]
            row["cheapest_nightly_price"] = nightly_price
            row["total_price"] = round(
                nightly_price * nights, 2
            )
            row["within_budget"] = nightly_price <= budget
            row["price_status"] = "available"

        else:

            row["cheapest_site"] = None
            row["cheapest_nightly_price"] = None
            row["total_price"] = None
            row["within_budget"] = False
            row["price_status"] = "unavailable"

        results.append(row)

    df = pd.DataFrame(results)

    if "cheapest_nightly_price" in df.columns:
        df = df.sort_values(
            "cheapest_nightly_price",
            na_position="last"
        )

    return df

# ------------------------------------------
# 5. RUN THE PROGRAM
# ------------------------------------------

if __name__ == "__main__":

    hotels_df = search_hotels(
        check_in="2027-03-12",
        nights=3,
        guests=2,
        budget=180,
        hotel_count=50
    )

    output_file = OUTPUT_DIR / "t4_hotels_preliminary.csv"

    hotels_df.to_csv(output_file, index=False)

    print("\nHotel price comparison:")

    columns = [
        "hotel_name",
        "cheapest_site",
        "cheapest_nightly_price",
        "total_price",
        "within_budget"
    ]

    print(
        hotels_df.reindex(columns=columns)
        .to_string(index=False)
    )

    print(f"\nResults saved to {output_file}")

    if "within_budget" in hotels_df.columns:

        affordable = hotels_df[
            hotels_df["within_budget"] == True
        ]

        if not affordable.empty:

            cheapest = affordable.iloc[0]

            print("\nCheapest hotel within budget:")
            print(cheapest["hotel_name"])
            print(cheapest["cheapest_site"])
            print(
                f"${cheapest['cheapest_nightly_price']}/night"
            )

        else:
            print("\nNo available hotels within budget.")
