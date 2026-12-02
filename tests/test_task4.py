import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch, Mock

import pandas as pd
import requests

from src.travel.geospatial import point_in_polygon, get_neighborhood, haversine
from src.travel.hotel_api import get_response, summarize_rates, APIError, validate_stay, validate_xotelo
from src.travel.hotel_search import search_hotels, choose_cheapest, find_nearby_hotels, load_task2_top_five, export_results

# Synthetic geometry for unit tests only; not actual Seattle boundaries.
def ring(x1,y1,x2,y2):
    return [[x1,y1],[x2,y1],[x2,y2],[x1,y2],[x1,y1]]

BOUNDARIES = {'type':'FeatureCollection','features':[
    {'properties':{'neighborhood':'Test West'},'geometry':{'type':'Polygon','coordinates':[ring(-123,47,-122.34,48)]}},
    {'properties':{'neighborhood':'Test East'},'geometry':{'type':'MultiPolygon','coordinates':[[ring(-122.34,47,-122,48)]]}}
]}

# Rate structure and values taken from the user's supplied Mediterranean Inn response.
RATES = [{'code':'BookingCom','name':'Booking.com','rate':168,'tax':None},
         {'code':'Vio','name':'Vio.com','rate':142,'tax':None},
         {'code':'Agoda','name':'Agoda.com','rate':140,'tax':None},
         {'code':'CtripTA','name':'Trip.com','rate':159,'tax':None},
         {'code':'MyHotelShopWIHP','name':'Hotel Website','rate':164,'tax':None}]


class TestGeo(unittest.TestCase):
    def test_polygon_hole_and_edges(self):
        polygon = [ring(0,0,10,10),ring(3,3,7,7)]
        self.assertTrue(point_in_polygon(1,1,polygon))
        self.assertFalse(point_in_polygon(5,5,polygon))
        self.assertFalse(point_in_polygon(11,1,polygon))
        self.assertTrue(point_in_polygon(0,5,polygon))
        self.assertTrue(point_in_polygon(3,5,polygon))
    def test_neighborhood(self):
        self.assertEqual(get_neighborhood(47.62,-122.35,BOUNDARIES),'Test West')
        self.assertEqual(get_neighborhood(47.62,-122.33,BOUNDARIES),'Test East')
        self.assertIsNone(get_neighborhood(50,-122.35,BOUNDARIES))
    def test_haversine(self):
        self.assertAlmostEqual(haversine(0,0,0,1),111.1949,places=3)
        self.assertEqual(haversine(47,-122,47,-122),0)


class TestPrices(unittest.TestCase):
    def test_real_response(self):
        row = summarize_rates(RATES,3)
        self.assertEqual(row['cheapest_site'],'Agoda.com')
        self.assertEqual(row['cheapest_nightly_price'],140)
        self.assertEqual(row['total_price'],420)
        self.assertEqual(row['price_Booking.com'],168)
        self.assertIsNone(row['cheapest_tax_reported'])
    def test_missing_and_duplicate_prices(self):
        row = summarize_rates([{'name':'A','rate':None},{'name':'A','rate':80},
                               {'name':'A','rate':90},{'name':'B','rate':0}],2)
        self.assertEqual(row['price_A'],80)
        self.assertIsNone(row['price_B'])
        self.assertEqual(row['total_price'],160)
        self.assertEqual(summarize_rates([],3)['price_status'],'unavailable')
    def test_dates(self):
        self.assertEqual(validate_stay('2027-03-12',3,2,today=date(2026,11,28)), '2027-03-15')
        with self.assertRaises(ValueError):
            validate_stay('2026-11-20',3,2,today=date(2026,11,28))
    def test_cache_and_failure(self):
        response = Mock(status_code=200)
        response.json.return_value = {'error':None,'result':{'rates':RATES}}
        response.raise_for_status.return_value = None
        def validate(data):
            validate_xotelo(data,'rates')
        with tempfile.TemporaryDirectory() as tmp, patch('src.travel.hotel_api.requests.get',return_value=response) as request, patch('src.travel.hotel_api.time.sleep'):
            url = 'https://example.test/rates'
            _,meta = get_response(url,{'date':'A'},tmp,validate)
            self.assertEqual(meta['data_source'],'live')
            _,meta = get_response(url,{'date':'A'},tmp,validate)
            self.assertEqual(meta['data_source'],'cached')
            self.assertEqual(request.call_count,1)
            request.side_effect = requests.ConnectionError('simulated outage')
            _,meta = get_response(url,{'date':'A'},tmp,validate,refresh=True)
            self.assertEqual(meta['data_source'],'cached_fallback')
            self.assertTrue(meta['service_error'])
            self.assertEqual(len(list((Path(tmp)/'failures').glob('*.json'))),1)
            with self.assertRaises(APIError):
                get_response(url,{'date':'B'},tmp,validate,offline=True)


class TestIntegration(unittest.TestCase):
    def test_search_without_task2_and_exports(self):
        # Simulated listings and prices; no external requests.
        listings = [{'hotel_key':str(i),'hotel_name':f'Hotel {i}','latitude':47.62,'longitude':lon}
                    for i,lon in enumerate([-122.35,-122.345,-122.33,-122.0])]
        def rates(key,*args,**kwargs):
            return {'rates':[{'name':'A','rate':100+int(key)*10}], 'service_error':None,
                    'retrieved_at':'2026-11-28T00:00:00+00:00','data_source':'cached','cache_age_hours':1}
        start = (date.today()+timedelta(days=30)).isoformat()
        with patch('src.travel.hotel_search.iter_hotels',return_value=iter(listings)), patch('src.travel.hotel_search.get_hotel_rates',side_effect=rates):
            hotels = search_hotels(start,3,2,180,4,boundaries=BOUNDARIES)
        self.assertEqual(len(hotels),4)
        pending = choose_cheapest(hotels,180)
        self.assertEqual(pending['cheapest_overall']['hotel_key'],'0')
        self.assertEqual(pending['incident_filter_status'],'pending_task2')
        self.assertIsNone(pending['cheapest_outside_top_five'])
        top = ['test west','A','B','C','D']
        choice = choose_cheapest(hotels,180,top,top+['Test East'])
        self.assertEqual(choice['cheapest_outside_top_five']['hotel_key'],'2')
        self.assertEqual(choose_cheapest(hotels,180,top,['Test West','Test East'])['incident_filter_status'],'neighborhood_name_mismatch')
        nearby = find_nearby_hotels('0',hotels)
        self.assertEqual(nearby['hotel_key'].tolist(),['1','2'])
        with tempfile.TemporaryDirectory() as tmp:
            result,keys = export_results(hotels, ['0','1'],tmp,preliminary=True)
            self.assertEqual(set(result['selected_hotel_key']),{'0','1'})
            self.assertTrue((Path(tmp)/'t4_hotels_preliminary.csv').exists())
            self.assertTrue((Path(tmp)/'t4_nearby_preliminary.csv').exists())
            self.assertIsNone(load_task2_top_five(Path(tmp)/'not_ready.json',3))
            f=Path(tmp)/'top.json'; f.write_text(json.dumps({'month':3,'top_five':top}))
            self.assertEqual(load_task2_top_five(f,3),top)
            with self.assertRaises(ValueError):
                load_task2_top_five(f,7)

if __name__ == '__main__':
    unittest.main()
