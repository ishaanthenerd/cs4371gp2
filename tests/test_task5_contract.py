"""Travel compatibility tests; optionally exercise an unchanged external adapter.

Set SAFESTAY_ADAPTER_PATH to the team's data_sources.py for the integration test.
The test-only mock_services placeholder must never be called by Task 4 or Task 8.
"""
import importlib.util
import hashlib
import os
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

import pandas as pd

from src.travel.compatibility import hotel_fields, full_catalog


class CompatibilityTests(unittest.TestCase):
    def test_sources_prices_and_catalog_survive_adapter_operations(self):
        raw = pd.DataFrame({'hotel_key': ['a', 'b'], 'hotel_name': ['A', 'B'],
            'cheapest_nightly_price': [100, None], 'data_source': ['cached_fallback', 'unavailable'],
            'price_Booking.com': [100, None], 'price_status': ['available', 'unavailable'],
            'price_basis': ['base rate', 'base rate']})
        result = hotel_fields(raw, preserve_catalog=True)
        self.assertEqual(result.price_source.tolist(), ['cached', 'unavailable'])
        self.assertEqual(result.prices_by_site.iloc[0], {'Booking.com': 100.0})
        filtered = pd.DataFrame(result).copy()
        # This constructor is what data_sources._rename uses; it discards attrs.
        filtered = filtered.rename(columns={}).dropna(subset=['nightly_price']).reset_index(drop=True)
        self.assertEqual(len(full_catalog(filtered)), 2)

    def test_normalized_only_input(self):
        normalized = pd.DataFrame({'hotel_id': ['a'], 'name': ['A'], 'nightly_price': [99]})
        result = full_catalog(normalized)
        self.assertEqual(result.hotel_key.iloc[0], 'a')
        self.assertEqual(result.cheapest_nightly_price.iloc[0], 99)


@unittest.skipUnless(os.getenv('SAFESTAY_ADAPTER_PATH'), 'Set SAFESTAY_ADAPTER_PATH to test the unchanged adapter')
class ExternalAdapterTests(unittest.TestCase):
    def test_real_task4_task8_through_unchanged_adapter(self):
        adapter_path = Path(os.environ['SAFESTAY_ADAPTER_PATH'])
        original_hash = hashlib.sha256(adapter_path.read_bytes()).hexdigest()
        stub = types.ModuleType('mock_services')
        def forbidden(*args, **kwargs):
            raise AssertionError('Task 4/8 must use real functions, not mock services')
        for name in ['get_monthly_outlook', 'get_best_months', 'search_hotels',
                     'get_nearby_hotels', 'rank_attractions', 'rank_neighborhoods']:
            setattr(stub, name, forbidden)
        src = str(Path(__file__).resolve().parents[2])
        with patch.dict(sys.modules, {'mock_services': stub}), patch.object(sys, 'path', [src, *sys.path]), \
                patch.dict(os.environ, {'SAFESTAY_USE_MOCK': '0'}), \
                patch('requests.get', side_effect=AssertionError('Network disabled in contract test')), \
                patch('requests.post', side_effect=AssertionError('Network disabled in contract test')):
            spec = importlib.util.spec_from_file_location('task5_contract_under_test', adapter_path)
            adapter = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(adapter)
            for key in ['t4_search', 't4_nearby', 't8_attractions', 't8_neighborhoods']:
                self.assertEqual(adapter.SOURCE_STATUS[key], 'real')
            hotels = adapter.get_hotels('2027-03-12', 3, 2, 180)
            self.assertEqual(len(hotels), 48)
            self.assertEqual(set(hotels.price_source), {'cached'})
            self.assertEqual(adapter.price_info(hotels)['price_source'], 'cached')
            for prices in hotels.prices_by_site:
                self.assertNotIn('basis', prices)
                self.assertNotIn('status', prices)
                self.assertTrue(all(isinstance(v, (float, int)) for v in prices.values()))
            self.assertEqual(len(full_catalog(hotels)), 50)
            nearby = adapter.get_nearby(hotels.hotel_id.iloc[0], hotels)
            self.assertTrue({'hotel_id', 'name', 'nightly_price', 'distance_km'} <= set(nearby))
            places = adapter.get_attractions(3, None, hotels)
            areas = adapter.get_neighborhoods(3, None, hotels, 180)
            self.assertEqual(len(places), 634)
            self.assertEqual(len(areas), 58)
            self.assertTrue({'attraction', 'cheapest_nearby_price', 'avg_monthly_incidents', 'score', 'rank'} <= set(places))
            self.assertTrue({'n_attractions', 'hotels_in_budget', 'median_price', 'avg_monthly_incidents', 'score', 'rank'} <= set(areas))
            self.assertTrue(places.avg_monthly_incidents.isna().all())
            self.assertEqual(set(places.ranking_status), {'provisional_pending_task2'})
            baseline = pd.read_csv(Path(src)/'travel/outputs/t8_attractions_3.csv').set_index('osm_id')
            pd.testing.assert_series_equal(places.set_index('osm_id').hotels_within_1km.sort_index(),
                baseline.hotels_within_1km.sort_index(), check_names=False)
            self.assertEqual(len(adapter.get_hotels('2027-03-12', 3, 2, None)), 48)
            print('Unchanged adapter: real Task 4/8, 48 priced hotels, full catalog 50, 634 places, 58 neighborhoods.')
        self.assertEqual(hashlib.sha256(adapter_path.read_bytes()).hexdigest(), original_hash)


if __name__ == '__main__':
    unittest.main()
