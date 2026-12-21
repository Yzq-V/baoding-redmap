import sys
sys.path.insert(0, '.')
from app import create_app
from trip import service
app = create_app(); app.config['TESTING'] = True
c = app.test_client()
combos = [
    {'go': '1', 'days': '1', 'pace': 'normal'},
    {'go': '1', 'days': '1', 'pace': 'relaxed'},
    {'go': '1', 'days': '1', 'pace': 'packed'},
    {'go': '1', 'days': '2', 'pace': 'normal'},
    {'go': '1', 'scope': 'candidate', 'sites': '10,1,2', 'days': '1', 'pace': 'relaxed'},
    {'go': '1', 'scope': 'candidate', 'sites': '10,1,2', 'days': '1', 'pace': 'normal'},
    {'go': '1', 'scope': 'candidate', 'sites': '10,1', 'days': '1', 'pace': 'normal'},
    {'go': '1', 'days': '1', 'mode': 'walking'},
]
for q in combos:
    r = c.get('/plan/', query_string=q)
    h = r.get_data(as_text=True)
    import re
    days = re.findall(r'id="trip-day-(\d+)"', h)
    stops = len(re.findall(r'trip-tl__row--stop', h))
    print(q, r.status_code, 'days', days, 'stops', stops, 'sugg', '补位建议' in h, 'btn', h.count('加入候选并重排'))
with app.app_context():
    from models import Trip, TripItem
    print('trips', [(t.trip_id, t.user_id, t.title, t.days) for t in Trip.query.all()])
    import db.reset_demo as rd
    print('demo_trips def:', getattr(rd, 'demo_trips', None))
