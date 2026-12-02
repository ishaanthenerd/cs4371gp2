import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

import pandas as pd
import requests
from src.travel import task8 as t

BOUNDARIES = {'features': [{'properties': {'neighborhood': 'Test'},
    'geometry': {'type': 'Polygon', 'coordinates': [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]}}]}


def element(ident=1, **overrides):
    return {'type': 'node', 'id': ident, 'lat': .5, 'lon': .5,
            'tags': {'name': 'Museum', 'tourism': 'museum', 'wikidata': 'Q1'}, **overrides}


class Task8Tests(unittest.TestCase):
    def test_query_categories(self):
        query = t.build_query(BOUNDARIES)
        for category in t.TOURISM:
            self.assertIn(category, query)
        self.assertIn('"park"', query)
        self.assertIn('out center', query)
        self.assertIn('(0,0,1,1)', query)

    def test_mapping_and_identity(self):
        data = {'elements': [element(), element(), element(2, lat=5),
            element(3, tags={'tourism': 'museum'}),
            element(4, type='way', center={'lat': .6, 'lon': .6},
                    tags={'name': 'Park', 'leisure': 'park'})]}
        result = t.map_attractions(data, BOUNDARIES)
        self.assertEqual(result.osm_id.tolist(), ['node/1', 'way/4'])
        self.assertEqual(result.has_wiki_tag.tolist(), [True, False])
        self.assertEqual(result.coordinate_method.iloc[1], 'bounding_box_center')

    def test_partial_overpass_rejected(self):
        with self.assertRaises(t.APIError):
            t.validate_overpass({'elements': [element()], 'remark': 'runtime error: timeout'})

    def test_nearby_and_pending_incidents(self):
        attractions = t.map_attractions({'elements': [element()]}, BOUNDARIES)
        hotels = pd.DataFrame({'hotel_key': ['a', 'b', 'c'], 'hotel_name': ['A', 'B', 'C'],
            'latitude': [.5, .5, .8], 'longitude': [.5, .501, .8], 'neighborhood': ['Test']*3,
            'cheapest_nightly_price': [100, None, 50], 'retrieved_at': ['2026-11-29']*3,
            'cache_age_hours': [1]*3, 'check_in': ['2027-03-12']*3, 'check_out': ['2027-03-15']*3})
        places, areas = t.analyze(attractions, hotels, BOUNDARIES, 3, 100)
        self.assertEqual(places.hotels_within_1km.iloc[0], 2)
        self.assertEqual(places.cheapest_hotel_key.iloc[0], 'a')
        self.assertTrue(places.average_reported_incidents.isna().all())
        self.assertEqual(areas.hotels_within_budget.iloc[0], 2)
        self.assertEqual(areas.median_nightly_price.iloc[0], 75)
        hotels['cheapest_nightly_price'] = float('nan')
        places, areas = t.analyze(attractions, hotels, BOUNDARIES, 3, 100)
        self.assertTrue(places.cheapest_nightly_price.isna().all())
        self.assertEqual(areas.hotels_within_budget.iloc[0], 0)

    def test_cache_offline_and_outage(self):
        response = Mock()
        response.json.return_value = {'elements': [element()]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(t, 'ROOT', Path(tmp)), \
                patch.object(t.requests, 'post', return_value=response) as request:
            _, meta = t.fetch_attractions(BOUNDARIES)
            self.assertEqual(meta['data_source'], 'live')
            t.fetch_attractions(BOUNDARIES, offline=True)
            self.assertEqual(request.call_count, 1)
            request.side_effect = requests.ConnectionError('test outage')
            _, meta = t.fetch_attractions(BOUNDARIES, refresh=True)
            self.assertEqual(meta['data_source'], 'cached_fallback')
            self.assertIn('test outage', meta['service_error'])

    def test_bad_hotel_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'hotels.csv'
            path.write_text('hotel_key\na\n')
            with self.assertRaisesRegex(ValueError, 'missing columns'):
                t.load_hotels(path, BOUNDARIES)

    def test_export_pipeline_and_minimum(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'hotels.csv'
            pd.DataFrame({'hotel_key': ['a'], 'hotel_name': ['A'], 'latitude': [.5],
                'longitude': [.5], 'cheapest_nightly_price': [100],
                'retrieved_at': ['2026-11-29T00:00:00+00:00'], 'currency': ['USD'],
                'check_in': ['2027-03-12'], 'check_out': ['2027-03-15'],
                'guests': [2], 'rooms': [1]}).to_csv(path, index=False)
            meta = {'retrieved_at': '2026-11-29T00:00:00+00:00', 'data_source': 'cached',
                    'cache_age_hours': 1, 'service_error': None}
            with patch.object(t, 'load_boundaries', return_value=BOUNDARIES), \
                    patch.object(t, 'fetch_attractions', return_value=(
                        {'elements': [element(i) for i in range(30)]}, meta)) as fetch:
                places, areas = t.run(3, hotel_path=path, output_dir=tmp)
                self.assertEqual(len(places), 30)
                self.assertTrue((Path(tmp)/'t8_summary_3.md').exists())
                self.assertTrue((Path(tmp)/'t8_metadata_3.json').exists())
                self.assertTrue(areas.average_reported_incidents.isna().all())
                fetch.return_value = ({'elements': [element()]}, meta)
                with self.assertRaisesRegex(ValueError, 'at least 30'):
                    t.run(3, hotel_path=path, output_dir=tmp)


if __name__ == '__main__':
    unittest.main()
