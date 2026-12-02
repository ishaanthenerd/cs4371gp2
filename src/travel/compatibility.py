"""Task 5-facing fields, while retaining the standalone travel data contract."""
from io import StringIO
import math
import sys

import pandas as pd

CATALOG_ATTR = 'travel_full_catalog_json'
CATALOG_COLUMN = '_travel_catalog_json'


def effective_budget(budget):
    """None means no price ceiling; downstream scoring requires a finite number."""
    return sys.float_info.max if budget is None else budget


def hotel_fields(hotels, preserve_catalog=False):
    result = hotels.copy()
    for original, public in [('hotel_key', 'hotel_id'), ('hotel_name', 'name'),
                              ('cheapest_nightly_price', 'nightly_price')]:
        result[public] = result[original]
    sources = result.get('data_source', pd.Series('unknown', index=result.index))
    result['price_source'] = sources.replace({'cached_fallback': 'cached'}).fillna('unknown')
    excluded = {'price_basis', 'price_status', 'price_error', 'price_source', 'price_per_night'}
    columns = [c for c in result if c.startswith('price_') and c not in excluded]
    result['prices_by_site'] = pd.Series([
        {c[6:]: float(row[c]) for c in columns
         if isinstance(row[c], (int, float)) and not isinstance(row[c], bool)
         and math.isfinite(row[c]) and row[c] > 0}
        for _, row in result.iterrows()], index=result.index, dtype=object)
    if preserve_catalog:
        # The adapter reconstructs a DataFrame (which discards attrs), then drops
        # unpriced rows. A private column carries the catalog across that boundary.
        # Standalone CSV export excludes this transport-only column.
        payload = hotels.drop(columns=[CATALOG_COLUMN], errors='ignore').to_json(orient='split', index=False)
        result.attrs[CATALOG_ATTR] = payload
        result[CATALOG_COLUMN] = payload
    return result


def full_catalog(hotels):
    saved = hotels.attrs.get(CATALOG_ATTR)
    if not saved and CATALOG_COLUMN in hotels and not hotels.empty:
        payloads = hotels[CATALOG_COLUMN].dropna().unique()
        if len(payloads) > 1:
            raise ValueError('Do not mix hotel catalogs from different searches.')
        saved = payloads[0] if len(payloads) else None
    result = (pd.read_json(StringIO(saved), orient='split', convert_dates=False,
                           dtype={'hotel_key': str}) if saved else hotels.copy())
    for public, original in [('hotel_id', 'hotel_key'), ('name', 'hotel_name'),
                              ('nightly_price', 'cheapest_nightly_price'),
                              ('price_source', 'data_source')]:
        if original not in result and public in result:
            result[original] = result[public]
    return result
