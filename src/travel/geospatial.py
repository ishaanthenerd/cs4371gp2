"""Seattle MCPP boundary download and hand-written spatial algorithms (also for Task 8)."""
import math
import json
from pathlib import Path

if __package__:
    from .hotel_api import get_response, write_json, APIError, PROJECT_DIR
else:
    from hotel_api import get_response, write_json, APIError, PROJECT_DIR

BOUNDARY_URL = 'https://services.arcgis.com/ZOyb2t4B0UYuYNYH/ArcGIS/rest/services/SPD_Boundaries/FeatureServer/0/query'
BOUNDARY_PATH = PROJECT_DIR / 'data/boundaries/seattle_neighborhoods.geojson'


def validate_geojson(data):
    if data.get('type') != 'FeatureCollection' or not data.get('features') or data.get('exceededTransferLimit'):
        raise APIError('Expected a complete, nonempty GeoJSON FeatureCollection')
    for feature in data['features']:
        geometry = feature.get('geometry') or {}
        if geometry.get('type') not in ('Polygon', 'MultiPolygon') or not (feature.get('properties') or {}).get('neighborhood'):
            raise APIError('Boundary feature missing polygon or neighborhood name')
        rings = geometry['coordinates'] if geometry['type'] == 'Polygon' else [r for p in geometry['coordinates'] for r in p]
        if not rings or any(len(r) < 4 for r in rings):
            raise APIError('Invalid polygon rings')
        for ring in rings:
            if any(not (-180 <= pt[0] <= 180 and -90 <= pt[1] <= 90) for pt in ring):
                raise APIError('Expected WGS84 longitude/latitude coordinates')


def load_boundaries(path=BOUNDARY_PATH, refresh=False, offline=False):
    path = Path(path)
    if path.exists() and not refresh:
        data = json.loads(path.read_text(encoding='utf-8'))
        validate_geojson(data)
        return data
    try:
        data, meta = get_response(BOUNDARY_URL, {'where': '1=1', 'outFields': 'neighborhood',
                                  'returnGeometry': 'true', 'outSR': 4326, 'f': 'geojson'},
                                  PROJECT_DIR / 'cache/boundaries', validate_geojson, refresh, offline)
    except APIError:
        if path.exists():
            data = json.loads(path.read_text(encoding='utf-8'))
            validate_geojson(data)
            print('Boundary download failed; using saved GeoJSON.')
            return data
        raise
    write_json(path, data)
    write_json(path.with_suffix('.metadata.json'), {'source': BOUNDARY_URL, **meta})
    return data


def _on_segment(x, y, ax, ay, bx, by, eps=1e-10):
    dx, dy = bx-ax, by-ay
    length = math.hypot(dx, dy)
    if length <= eps:
        return math.hypot(x-ax, y-ay) <= eps
    cross = (x-ax)*dy - (y-ay)*dx
    return abs(cross) <= eps*length and min(ax,bx)-eps <= x <= max(ax,bx)+eps and min(ay,by)-eps <= y <= max(ay,by)+eps


def ring_location(longitude, latitude, ring):
    """Ray casting: -1 outside, 0 on an edge, 1 inside. Half-open crossings avoid double-counting vertices."""
    x, y = longitude, latitude
    inside = False
    for i, point in enumerate(ring):
        ax, ay = ring[i-1][:2]
        bx, by = point[:2]
        if _on_segment(x, y, ax, ay, bx, by):
            return 0
        if (ay > y) != (by > y):
            crossing_x = ax + (y-ay)*(bx-ax)/(by-ay)
            if x < crossing_x:
                inside = not inside
    return 1 if inside else -1


def point_in_polygon(longitude, latitude, rings):
    """GeoJSON polygon, including interior holes. Polygon edges count as contained."""
    if not rings or ring_location(longitude, latitude, rings[0]) == -1:
        return False
    return not any(ring_location(longitude, latitude, hole) == 1 for hole in rings[1:])


def normalize_neighborhood(name):
    return ' '.join(str(name).strip().casefold().split())


def get_neighborhood(latitude, longitude, boundaries):
    """Return an MCPP name, or None. Deterministic alphabetical tie-break for shared edges."""
    matches = set()
    for feature in boundaries['features']:
        geometry = feature['geometry']
        polygons = [geometry['coordinates']] if geometry['type'] == 'Polygon' else geometry['coordinates']
        if any(point_in_polygon(longitude, latitude, rings) for rings in polygons):
            matches.add(feature['properties']['neighborhood'].strip())
    return sorted(matches, key=lambda s: (normalize_neighborhood(s), s))[0] if matches else None


def haversine(lat1, lon1, lat2, lon2):
    """Great-circle distance in km, not walking or driving distance."""
    lat1, lon1, lat2, lon2 = map(math.radians, (lat1, lon1, lat2, lon2))
    a = math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 6371.0 * 2 * math.asin(math.sqrt(min(1, max(0, a))))


if __name__ == '__main__':
    boundaries = load_boundaries()
    print(f"Loaded {len(boundaries['features'])} Seattle MCPP boundary features.")
    print('Mediterranean Inn:', get_neighborhood(47.623116, -122.356865, boundaries))
