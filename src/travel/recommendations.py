"""Task 5 entry points backed by the real Task 8 pipeline.

The outlook parameter is accepted for interface compatibility. Until Task 2 is
integrated, incident averages remain missing and scores remain provisional.
"""
from functools import lru_cache
import json

from . import task8
from .compatibility import effective_budget, full_catalog


@lru_cache(maxsize=2)
def _mapped_attractions(response_json, boundaries_json):
    return task8.map_attractions(json.loads(response_json), json.loads(boundaries_json))


def _rank(month, outlook, hotels, budget, offline=False, refresh=False):
    catalog = full_catalog(hotels)
    if catalog.empty:
        raise ValueError('Task 8 needs a hotel catalog; run a hotel search first.')
    boundaries = task8.load_boundaries(offline=offline)
    response, meta = task8.fetch_attractions(boundaries, offline=offline, refresh=refresh)
    attractions = _mapped_attractions(json.dumps(response, sort_keys=True),
                                     json.dumps(boundaries, sort_keys=True)).copy()
    if len(attractions) < 30:
        raise ValueError('Task 8 requires at least 30 mapped attractions.')
    places, neighborhoods = task8.analyze(attractions, catalog, boundaries, month,
                                        effective_budget(budget))
    for table in (places, neighborhoods):
        table['avg_monthly_incidents'] = table['average_reported_incidents']
        table['score'] = table['provisional_score']
        table['outlook_status'] = 'pending_task2' if outlook is None else 'provided_not_integrated'
        table['osm_retrieved_at'] = meta['retrieved_at']
        table['osm_data_source'] = meta['data_source']
        table['osm_cache_age_hours'] = meta['cache_age_hours']
        table['osm_service_error'] = meta['service_error']
        table['attribution'] = task8.ATTRIBUTION
    places['attraction'] = places['name']
    places['cheapest_nearby_price'] = places['cheapest_nightly_price']
    neighborhoods['n_attractions'] = neighborhoods['attraction_count']
    neighborhoods['hotels_in_budget'] = neighborhoods['hotels_within_budget']
    # Keep both explicit medians; the public median is for affordable hotels.
    neighborhoods['median_price'] = neighborhoods['median_affordable_nightly_price']
    return places, neighborhoods


def rank_attractions(month, outlook, hotels, *, offline=False, refresh=False):
    """Task 5 signature; use the hotel search budget for provisional scoring."""
    catalog = full_catalog(hotels)
    budget = None
    if 'budget' in catalog:
        budgets = catalog['budget'].dropna().unique()
        if len(budgets) > 1:
            raise ValueError('Hotel catalog must describe one search budget.')
        if len(budgets):
            budget = float(budgets[0])
    return _rank(month, outlook, hotels, budget, offline, refresh)[0]


def rank_neighborhoods(month, outlook, hotels, budget, *, offline=False, refresh=False):
    """Task 5 signature; return provisional neighborhood rankings."""
    return _rank(month, outlook, hotels, budget, offline, refresh)[1]
