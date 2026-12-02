"""Task 4 orchestration, recommendations and CSV exports. No Task 2 dependency at import time."""
import argparse
import json
import math
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

if __package__:
    from .compatibility import effective_budget, hotel_fields, full_catalog
    from .hotel_api import APIError, iter_hotels, get_hotel_rates, summarize_rates, validate_stay, OUTPUT_DIR
    from .geospatial import load_boundaries, get_neighborhood, normalize_neighborhood, haversine
else:
    from compatibility import effective_budget, hotel_fields, full_catalog
    from hotel_api import APIError, iter_hotels, get_hotel_rates, summarize_rates, validate_stay, OUTPUT_DIR
    from geospatial import load_boundaries, get_neighborhood, normalize_neighborhood, haversine


HOTEL_COLUMNS = ['hotel_key', 'hotel_name', 'latitude', 'longitude', 'neighborhood',
                 'check_in', 'check_out', 'nights', 'guests', 'rooms', 'currency',
                 'cheapest_site', 'cheapest_nightly_price', 'total_price', 'within_budget',
                 'price_status', 'retrieved_at', 'data_source', 'cache_age_hours', 'service_error']
NEARBY_COLUMNS = ['selected_hotel_key', 'selected_hotel_name', 'hotel_key', 'hotel_name',
                  'distance_km', 'neighborhood', 'cheapest_site', 'cheapest_nightly_price',
                  'retrieved_at', 'data_source', 'cache_age_hours', 'price_status', 'service_error']


def search_hotels(check_in, nights, guests=2, budget=180, hotel_count=50,
                  refresh=False, offline=False, boundaries=None, progress=None):
    """Return a DataFrame of in-boundary Seattle hotels, including unavailable quotes.

    One room; all guests treated as adults. Budget means base USD nightly room price.
    Does not make a reservation. No Task 2 file is needed.
    """
    check_out = validate_stay(check_in, nights, guests)
    budget = effective_budget(budget)
    if not math.isfinite(budget) or budget <= 0:
        raise ValueError('Budget must be positive and finite.')
    if not isinstance(hotel_count, int) or isinstance(hotel_count, bool) or hotel_count < 1:
        raise ValueError('Hotel count must be a positive integer.')
    if refresh and offline:
        raise ValueError('Cannot refresh in offline mode.')
    if boundaries is None:
        boundaries = load_boundaries(offline=offline)
    rows = []
    consecutive_failures = 0
    # Prefer mapped hotels, and continue through listings until the target is reached.
    try:
        for hotel in iter_hotels(offline=offline):
            neighborhood = get_neighborhood(hotel['latitude'], hotel['longitude'], boundaries)
            if neighborhood is None:
                continue
            row = {**hotel, 'neighborhood': neighborhood, 'check_in': check_in,
                   'check_out': check_out, 'nights': nights, 'guests': guests, 'rooms': 1,
                   'currency': 'USD', 'price_basis': 'base room rate; taxes/fees not included',
                   'budget': budget, 'within_budget': False}
            if progress:
                progress(f"[{len(rows)+1}/{hotel_count}] {hotel['hotel_name']}")
            # Avoid hammering a failing service. Matching cache is still usable.
            cache_only = offline or consecutive_failures >= 3
            try:
                rate_data = get_hotel_rates(hotel['hotel_key'], check_in, nights, guests,
                                            refresh=refresh and not cache_only, offline=cache_only)
                rates = rate_data.pop('rates')
                row.update(rate_data)
                row.update(summarize_rates(rates, nights))
                row['within_budget'] = (row['cheapest_nightly_price'] is not None and
                                        row['cheapest_nightly_price'] <= budget)
                if not cache_only:
                    consecutive_failures = consecutive_failures + 1 if rate_data['service_error'] else 0
                if cache_only and not offline:
                    row['service_error'] = 'Repeated API failures; matching cache used.'
            except APIError as exc:
                if not cache_only:
                    consecutive_failures += 1
                row.update(summarize_rates([], nights))
                row.update({'data_source': 'unavailable', 'retrieved_at': None,
                            'cache_age_hours': None, 'service_error': str(exc)})
                if cache_only and not offline:
                    row['service_error'] = 'Repeated API failures; ' + row['service_error']
            rows.append(row)
            if len(rows) >= hotel_count:
                break
    except APIError as exc:
        if not rows:
            raise
        if progress:
            progress(f'Listing service failed: {exc}. Returning partial results.')
        # Preserve the failure on the returned table, even when no callback is used.
        for row in rows:
            row['listing_service_error'] = str(exc)
    df = pd.DataFrame(rows)
    for column in HOTEL_COLUMNS:
        if column not in df:
            df[column] = None
    df = df.sort_values(['cheapest_nightly_price', 'hotel_key'], na_position='last').reset_index(drop=True)
    return hotel_fields(df, preserve_catalog=True)


def load_task2_top_five(path, month):
    """Explicit JSON contract: month number and five actual ranked MCPP names.
    Missing file means pending, not an empty exclusion list.
    """
    if path is None or not Path(path).exists():
        return None
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('month') != month:
        raise ValueError('Task 2 file must correspond to the check-in month.')
    names = data.get('top_five')
    if not isinstance(names, list) or len(names) != 5 or any(not isinstance(n, str) or not n.strip() for n in names):
        raise ValueError('Task 2 must provide exactly five nonempty neighborhood names.')
    if len({normalize_neighborhood(n) for n in names}) != 5:
        raise ValueError('Task 2 neighborhood names must be distinct.')
    return names


def choose_cheapest(hotels, budget, top_five=None, boundary_names=None):
    """Two recommendations; do not guess missing incident rankings."""
    affordable = hotels.loc[hotels['cheapest_nightly_price'].notna() &
                            (pd.to_numeric(hotels['cheapest_nightly_price'], errors='coerce') <= budget)].copy()
    affordable = affordable.sort_values(['cheapest_nightly_price', 'hotel_key'])
    result = {'cheapest_overall': None if affordable.empty else affordable.iloc[0].to_dict(),
              'cheapest_outside_top_five': None, 'incident_filter_status': 'pending_task2'}
    if top_five is None:
        return result
    if len(top_five) != 5 or len({normalize_neighborhood(n) for n in top_five}) != 5:
        raise ValueError('Supply five distinct actual Task 2 neighborhood names.')
    excluded = {normalize_neighborhood(n) for n in top_five}
    if boundary_names is not None and not excluded <= {normalize_neighborhood(n) for n in boundary_names}:
        result['incident_filter_status'] = 'neighborhood_name_mismatch'
        return result
    eligible = affordable.loc[affordable['neighborhood'].notna() &
                              ~affordable['neighborhood'].map(normalize_neighborhood).isin(excluded)]
    result['incident_filter_status'] = 'no_eligible_hotel' if eligible.empty else 'applied'
    if not eligible.empty:
        result['cheapest_outside_top_five'] = eligible.iloc[0].to_dict()
    return result


def find_nearby_hotels(selected_hotel_key, hotels, radius_km=2.0):
    """Every other hotel in the retrieved catalog within the radius, priced ones first."""
    if not math.isfinite(radius_km) or radius_km <= 0:
        raise ValueError('Radius must be positive and finite.')
    selected = hotels.loc[hotels['hotel_key'] == selected_hotel_key]
    if selected.empty:
        raise ValueError(f'Unknown hotel key: {selected_hotel_key}')
    origin = selected.iloc[0]
    rows = []
    for _, hotel in hotels.iterrows():
        if hotel['hotel_key'] == selected_hotel_key:
            continue
        distance = haversine(origin['latitude'], origin['longitude'], hotel['latitude'], hotel['longitude'])
        if distance <= radius_km:
            rows.append({'selected_hotel_key': selected_hotel_key, 'selected_hotel_name': origin['hotel_name'],
                         'distance_km': distance, **{k: hotel.get(k) for k in NEARBY_COLUMNS[2:] if k != 'distance_km'}})
    df = pd.DataFrame(rows, columns=NEARBY_COLUMNS)
    if not df.empty:
        df = df.sort_values(['cheapest_nightly_price', 'distance_km', 'hotel_key'], na_position='last')
        df['distance_km'] = df['distance_km'].round(4)
    return df.reset_index(drop=True)


def get_nearby_hotels(hotel_id, hotels, radius_km=2.0):
    """Task 5 interface; accepts its normalized hotel table and retained catalog."""
    return hotel_fields(find_nearby_hotels(hotel_id, full_catalog(hotels), radius_km))


def export_results(hotels, selected_keys=None, output_dir=OUTPUT_DIR, preliminary=False):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    if selected_keys is None:
        selected_keys = hotels.loc[hotels['cheapest_nightly_price'].notna(), 'hotel_key'].head(2).tolist()
        if len(selected_keys) < 2:
            selected_keys += [k for k in hotels['hotel_key'] if k not in selected_keys][:2-len(selected_keys)]
    if len(set(selected_keys)) < 2:
        raise ValueError('Select at least two distinct hotels for the nearby CSV.')
    nearby = pd.concat([find_nearby_hotels(k, hotels) for k in dict.fromkeys(selected_keys)], ignore_index=True)
    suffix = '_preliminary' if preliminary else ''
    hotels.drop(columns=['_travel_catalog_json'], errors='ignore').to_csv(output_dir / f't4_hotels{suffix}.csv', index=False)
    nearby.to_csv(output_dir / f't4_nearby{suffix}.csv', index=False)
    return nearby, selected_keys


def print_recommendation(label, hotel):
    if hotel is None:
        print(f'{label}: no available match')
        return
    print(f"{label}: {hotel['hotel_name']} ({hotel['neighborhood']}) | "
          f"{hotel['cheapest_site']} | ${hotel['cheapest_nightly_price']:.2f}/night | "
          f"${hotel['total_price']:.2f} base stay total | {hotel['data_source']} | "
          f"retrieved {hotel['retrieved_at']} | cache age {hotel['cache_age_hours']:.3f} hours")


def main():
    parser = argparse.ArgumentParser(description='SafeStay Seattle Task 4')
    parser.add_argument('--check-in', default=(date.today()+timedelta(days=30)).isoformat())
    parser.add_argument('--nights', type=int, default=3)
    parser.add_argument('--guests', type=int, default=2)
    parser.add_argument('--budget', type=float, default=180)
    parser.add_argument('--count', type=int, default=50)
    parser.add_argument('--task2', type=Path, help='Optional JSON file containing actual Task 2 top five')
    parser.add_argument('--select', action='append', help='Hotel key for nearby search; repeat at least twice')
    parser.add_argument('--output-dir', default=str(OUTPUT_DIR))
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--refresh', action='store_true')
    group.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    try:
        boundaries = load_boundaries(offline=args.offline)
        names = [f['properties']['neighborhood'] for f in boundaries['features']]
        hotels = search_hotels(args.check_in, args.nights, args.guests, args.budget, args.count,
                               args.refresh, args.offline, boundaries, print)
        top_five = load_task2_top_five(args.task2, date.fromisoformat(args.check_in).month)
        choices = choose_cheapest(hotels, args.budget, top_five, names)
        priced = hotels['cheapest_nightly_price'].notna().sum()
        preliminary = args.count < 50 or len(hotels) < 50 or priced < 50
        nearby, keys = export_results(hotels, args.select, args.output_dir, preliminary)
        print(f'\nMapped hotels: {len(hotels)}; hotels with rates: {priced}')
        print(f'Nearby searches: {keys}; {len(nearby)} alternative rows.')
        print_recommendation('Cheapest within budget', choices['cheapest_overall'])
        if choices['incident_filter_status'] == 'pending_task2':
            print('Incident-based recommendation pending Task 2. No neighborhood ranking assumed.')
        elif choices['incident_filter_status'] == 'neighborhood_name_mismatch':
            print('Task 2 names do not match MCPP boundaries; reconcile names before filtering.')
        else:
            print_recommendation('Cheapest outside Task 2 top five by reported incidents', choices['cheapest_outside_top_five'])
        if hotels['service_error'].notna().any() or ('listing_service_error' in hotels and hotels['listing_service_error'].notna().any()):
            print('Some API requests failed; see source, cache age and service_error columns.')
        if preliminary:
            print('Preliminary output only: rerun with at least 50 mapped hotels and available rates.')
        else:
            print('Task 4 CSVs written. Incident-based recommendation still requires Task 2 if pending.')
    except (APIError, ValueError, OSError) as exc:
        parser.exit(1, f'Error: {exc}\n')


if __name__ == '__main__':
    main()
