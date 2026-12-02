"""Standalone Seattle attractions and provisional recommendations (Task 2 pending)."""
import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent
TASK4 = ROOT
if __package__:
    from .geospatial import load_boundaries, get_neighborhood, haversine
    from .hotel_api import APIError, write_json
else:
    from geospatial import load_boundaries, get_neighborhood, haversine
    from hotel_api import APIError, write_json

ENDPOINT = 'https://overpass-api.de/api/interpreter'
TOURISM = ('museum', 'gallery', 'viewpoint', 'zoo', 'aquarium', 'theme_park', 'attraction')
ATTRIBUTION = 'OpenStreetMap contributors (ODbL); https://www.openstreetmap.org/copyright'


def build_query(boundaries):
    points = []
    for feature in boundaries['features']:
        g = feature['geometry']
        polygons = [g['coordinates']] if g['type'] == 'Polygon' else g['coordinates']
        points.extend(point for polygon in polygons for ring in polygon for point in ring)
    west, east = min(p[0] for p in points), max(p[0] for p in points)
    south, north = min(p[1] for p in points), max(p[1] for p in points)
    bbox = f'{south},{west},{north},{east}'
    return (f'[out:json][timeout:25];('
            f'nwr["tourism"~"^({"|".join(TOURISM)})$"]["name"]({bbox});'
            f'nwr["leisure"="park"]["name"]({bbox}););out center;')


def validate_overpass(data):
    if not isinstance(data, dict) or data.get('remark') or not isinstance(data.get('elements'), list):
        raise APIError('Overpass returned an invalid or incomplete response.')


def fetch_attractions(boundaries, offline=False, refresh=False, endpoint=ENDPOINT):
    if offline and refresh:
        raise ValueError('Cannot refresh in offline mode.')
    query = build_query(boundaries)
    # Separate endpoint caches so changing servers cannot mislabel provenance.
    server_key = hashlib.sha256(endpoint.encode()).hexdigest()[:12]
    query_key = hashlib.sha256(query.encode()).hexdigest()
    cache = ROOT/'cache'/'overpass'/server_key/f'{query_key}.json'

    def read_cache(error=None):
        try:
            saved = json.loads(cache.read_text(encoding='utf-8'))
            validate_overpass(saved['response'])
            age = (datetime.now(timezone.utc)-datetime.fromisoformat(saved['retrieved_at'])).total_seconds()/3600
            return saved['response'], {'retrieved_at': saved['retrieved_at'],
                'cache_age_hours': max(0, age), 'service_error': error,
                'data_source': 'cached_fallback' if error else 'cached'}
        except (OSError, ValueError, KeyError, TypeError, APIError) as exc:
            raise APIError('No usable cached Overpass response. Run once online.') from exc

    if offline or (cache.exists() and not refresh):
        data, meta = read_cache()
    else:
        try:
            response = requests.post(endpoint, data={'data': query}, timeout=60,
                headers={'User-Agent': 'SafeStaySeattle-StudentProject/1.0', 'Accept': 'application/json'})
            response.raise_for_status()
            data = response.json()
            validate_overpass(data)
        except (requests.RequestException, ValueError, APIError) as exc:
            try:
                data, meta = read_cache(str(exc))
            except APIError:
                raise APIError(f'Overpass failed and no usable cache exists: {exc}') from exc
        else:
            stamp = datetime.now(timezone.utc).isoformat()
            write_json(cache, {'query': query, 'endpoint': endpoint,
                              'retrieved_at': stamp, 'response': data})
            meta = {'retrieved_at': stamp, 'cache_age_hours': 0.0,
                    'data_source': 'live', 'service_error': None}
    meta.update({'endpoint': endpoint, 'osm_base_timestamp': data.get('osm3s', {}).get('timestamp_osm_base'),
                 'query': query, 'attribution': ATTRIBUTION})
    return data, meta


def map_attractions(data, boundaries):
    """Unique OSM objects; ways/relations use Overpass bounding-box centers."""
    validate_overpass(data)
    rows, seen = [], set()
    for element in data['elements']:
        tags = element.get('tags') or {}
        name = str(tags.get('name', '')).strip()
        category = tags.get('tourism')
        if category not in TOURISM:
            category = 'park' if tags.get('leisure') == 'park' else None
        kind, ident = element.get('type'), element.get('id')
        if not name or not category or kind not in ('node', 'way', 'relation') or ident is None:
            continue
        key = f'{kind}/{ident}'
        position = element if kind == 'node' else element.get('center', {})
        lat, lon = position.get('lat'), position.get('lon')
        if (key in seen or not isinstance(lat, (int, float)) or not isinstance(lon, (int, float))
                or not -90 <= lat <= 90 or not -180 <= lon <= 180):
            continue
        neighborhood = get_neighborhood(lat, lon, boundaries)
        if neighborhood is None:
            continue
        seen.add(key)
        rows.append({'osm_id': key, 'name': name, 'category': category,
                     'latitude': lat, 'longitude': lon, 'neighborhood': neighborhood,
                     'coordinate_method': 'node' if kind == 'node' else 'bounding_box_center',
                     'wikipedia': tags.get('wikipedia'), 'wikidata': tags.get('wikidata'),
                     'has_wiki_tag': bool(tags.get('wikipedia') or tags.get('wikidata')),
                     'osm_url': f'https://www.openstreetmap.org/{key}'})
    columns = ['osm_id', 'name', 'category', 'latitude', 'longitude', 'neighborhood',
               'coordinate_method', 'wikipedia', 'wikidata', 'has_wiki_tag', 'osm_url']
    return pd.DataFrame(rows, columns=columns).sort_values('osm_id').reset_index(drop=True)


def load_hotels(path, boundaries):
    hotels = pd.read_csv(path, dtype={'hotel_key': str})
    required = {'hotel_key', 'hotel_name', 'latitude', 'longitude', 'cheapest_nightly_price',
                'check_in', 'check_out', 'guests', 'rooms', 'currency', 'retrieved_at'}
    if not required <= set(hotels):
        raise ValueError(f'Hotel CSV missing columns: {sorted(required-set(hotels))}')
    if hotels.empty or hotels.hotel_key.isna().any() or hotels.hotel_key.duplicated().any():
        raise ValueError('Hotel CSV must contain distinct, nonempty hotel keys.')
    for field in ('latitude', 'longitude', 'cheapest_nightly_price'):
        hotels[field] = pd.to_numeric(hotels[field], errors='coerce')
    if not (hotels.latitude.between(-90, 90) & hotels.longitude.between(-180, 180)).all():
        raise ValueError('Hotel coordinates must be valid latitude/longitude.')
    for field in ('check_in', 'check_out', 'guests', 'rooms', 'currency'):
        if hotels[field].isna().any() or hotels[field].nunique() != 1:
            raise ValueError(f'Hotel CSV must describe one consistent stay: {field}')
    if hotels.currency.iloc[0] != 'USD':
        raise ValueError('Hotel prices must be in USD.')
    hotels['cheapest_nightly_price'] = hotels.cheapest_nightly_price.where(
        hotels.cheapest_nightly_price.map(lambda v: math.isfinite(v) and v > 0))
    hotels['neighborhood'] = [get_neighborhood(r.latitude, r.longitude, boundaries)
                              for r in hotels.itertuples()]
    stamps = pd.to_datetime(hotels.retrieved_at, utc=True, errors='coerce')
    if (hotels.cheapest_nightly_price.notna() & stamps.isna()).any():
        raise ValueError('Priced hotels need valid retrieval timestamps.')
    hotels['cache_age_hours'] = (pd.Timestamp.now(tz='UTC')-stamps).dt.total_seconds()/3600
    return hotels


def analyze(attractions, hotels, boundaries, month, budget):
    if isinstance(month, bool) or not isinstance(month, int) or not 1 <= month <= 12:
        raise ValueError('Month must be an integer from 1 to 12.')
    if not math.isfinite(budget) or budget <= 0:
        raise ValueError('Budget must be positive and finite.')
    result = attractions.copy()
    counts, cheapest = [], []
    for attraction in result.itertuples():
        distances = hotels.apply(lambda h: haversine(attraction.latitude, attraction.longitude,
                                                     h.latitude, h.longitude), axis=1)
        nearby = hotels.loc[distances <= 1.0]
        counts.append(len(nearby))
        priced = nearby.loc[nearby.cheapest_nightly_price.notna()].sort_values(
            ['cheapest_nightly_price', 'hotel_key'])
        cheapest.append(None if priced.empty else priced.iloc[0])
    result['hotels_within_1km'] = counts
    for target, source in [('cheapest_hotel_key', 'hotel_key'), ('cheapest_hotel_name', 'hotel_name'),
                           ('cheapest_nightly_price', 'cheapest_nightly_price'),
                           ('hotel_retrieved_at', 'retrieved_at'), ('hotel_cache_age_hours', 'cache_age_hours')]:
        result[target] = [h[source] if h is not None else None for h in cheapest]
    # Documentation signal + hotel access + affordability. No incident proxy.
    result['provisional_score'] = (0.4*result.has_wiki_tag.astype(int)
        + 0.4*(result.hotels_within_1km/10).clip(upper=1)
        + 0.2*(pd.to_numeric(result.cheapest_nightly_price, errors='coerce') <= budget).astype(int))
    result = result.sort_values(['provisional_score', 'name', 'osm_id'], ascending=[False, True, True]).reset_index(drop=True)
    result['rank'] = result.index+1
    rows = []
    for name in sorted({f['properties']['neighborhood'].strip() for f in boundaries['features']}):
        local = hotels.loc[hotels.neighborhood == name]
        affordable = local.loc[local.cheapest_nightly_price <= budget]
        rows.append({'neighborhood': name, 'attraction_count': int((result.neighborhood == name).sum()),
                     'hotel_count': len(local), 'hotels_within_budget': len(affordable),
                     'median_nightly_price': local.cheapest_nightly_price.median() if local.cheapest_nightly_price.notna().any() else None,
                     'median_affordable_nightly_price': affordable.cheapest_nightly_price.median() if len(affordable) else None})
    areas = pd.DataFrame(rows)
    areas['median_affordable_nightly_price'] = pd.to_numeric(areas.median_affordable_nightly_price, errors='coerce')
    areas['provisional_score'] = (0.5*(areas.attraction_count/10).clip(upper=1)
        + 0.3*(areas.hotels_within_budget/5).clip(upper=1)
        + 0.2*(1-areas.median_affordable_nightly_price/budget).clip(lower=0, upper=1).fillna(0))
    areas = areas.sort_values(['provisional_score', 'neighborhood'], ascending=[False, True]).reset_index(drop=True)
    areas['rank'] = areas.index+1
    for table in (result, areas):
        table['month'] = month
        table['budget_usd'] = budget
        table['average_reported_incidents'] = None
        table['ranking_status'] = 'provisional_pending_task2'
        table['hotel_check_in'] = hotels.check_in.iloc[0]
        table['hotel_check_out'] = hotels.check_out.iloc[0]
    return result, areas


def run(month, budget=180, hotel_path=None, offline=False, refresh=False,
        output_dir=ROOT/'outputs', endpoint=ENDPOINT):
    if not 1 <= month <= 12 or not math.isfinite(budget) or budget <= 0:
        raise ValueError('Supply month 1-12 and a positive finite budget.')
    if offline and refresh:
        raise ValueError('Cannot refresh in offline mode.')
    if hotel_path is None:
        final = TASK4/'outputs/t4_hotels.csv'
        hotel_path = final if final.exists() else TASK4/'outputs/t4_hotels_preliminary.csv'
    boundaries = load_boundaries(offline=offline)
    hotels = load_hotels(hotel_path, boundaries)
    data, meta = fetch_attractions(boundaries, offline, refresh, endpoint)
    attractions = map_attractions(data, boundaries)
    if len(attractions) < 30:
        raise ValueError(f'Only {len(attractions)} mapped named attractions; Task 8 requires at least 30.')
    attractions, areas = analyze(attractions, hotels, boundaries, month, budget)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    for table in (attractions, areas):
        table['osm_retrieved_at'] = meta['retrieved_at']
        table['osm_data_source'] = meta['data_source']
        table['osm_cache_age_hours'] = meta['cache_age_hours']
        table['osm_service_error'] = meta['service_error']
    attractions.to_csv(output_dir/f't8_attractions_{month}.csv', index=False)
    areas.to_csv(output_dir/f't8_neighbourhoods_{month}.csv', index=False)
    summary = ('# Task 8 provisional results\n\n'
        'Task 2 incident averages and final rankings are pending. These are convenience rankings, not safety ratings.\n'
        'This is a deterministic table summary; LLM generation and number checking are pending integration.\n\n'
        f'Requested month: {month}. Budget: ${budget:.2f} USD per night.\n'
        f'Hotel prices are for {hotels.check_in.iloc[0]} to {hotels.check_out.iloc[0]}, '
        'not a monthly price forecast. Missing rates are unavailable, not free.\n'
        f'Attractions: {len(attractions)}. Hotels in supplied catalog: {len(hotels)}.\n\n'
        '## Top 10 places (provisional)\n\n```csv\n'
        + attractions.head(10)[['rank', 'name', 'neighborhood', 'hotels_within_1km', 'cheapest_nightly_price', 'provisional_score']].to_csv(index=False)
        + '```\n\n## Top 5 neighborhoods (provisional)\n\n```csv\n'
        + areas.head(5)[['rank', 'neighborhood', 'attraction_count', 'hotels_within_budget', 'median_nightly_price', 'provisional_score']].to_csv(index=False)
        + f'```\n\nSource: {ATTRIBUTION}.\nOverpass retrieved: {meta["retrieved_at"]}; '
        f'source: {meta["data_source"]}; cache age: {meta["cache_age_hours"]:.2f} hours.\n')
    (output_dir/f't8_summary_{month}.md').write_text(summary, encoding='utf-8')
    write_json(output_dir/f't8_metadata_{month}.json', {**meta, 'month': month, 'budget': budget,
        'hotel_file': str(Path(hotel_path).resolve()), 'hotel_sha256': hashlib.sha256(Path(hotel_path).read_bytes()).hexdigest(),
        'generated_at': datetime.now(timezone.utc).isoformat(), 'status': 'provisional_pending_task2',
        'hotel_check_in': hotels.check_in.iloc[0], 'hotel_check_out': hotels.check_out.iloc[0]})
    print(f'Wrote {len(attractions)} attractions and {len(areas)} neighborhoods to {output_dir}')
    print('Provisional rankings; Task 2, LLM summary, and app integration pending.')
    if meta['service_error']:
        print(f'Overpass failed; using cache: {meta["service_error"]}')
    return attractions, areas


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--month', type=int, required=True)
    parser.add_argument('--budget', type=float, default=180)
    parser.add_argument('--hotels', type=Path)
    parser.add_argument('--output-dir', type=Path, default=ROOT/'outputs')
    parser.add_argument('--endpoint', default=ENDPOINT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--offline', action='store_true')
    mode.add_argument('--refresh', action='store_true')
    args = parser.parse_args()
    try:
        run(args.month, args.budget, args.hotels, args.offline, args.refresh, args.output_dir, args.endpoint)
    except (APIError, ValueError, OSError) as exc:
        parser.exit(1, f'Error: {exc}\n')


if __name__ == '__main__':
    main()
