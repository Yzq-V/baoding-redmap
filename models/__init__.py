"""全站模型统一出口。

app.py 用 `from models import db`，各蓝图用 `from models import Site, Museum, ...`。
字段严格对应 db/init.sql 的真实结构，一个都不许改名。
"""
from extensions import db

from models.source import Source
from models.site import Site
from models.museum import Museum
from models.designation import Designation
from models.user import AppUser
from models.coord import SiteCoord
from models.photo import Photo
from models.checkin import Checkin
from models.site_intro import SiteIntro
from models.trip import Trip
from models.trip_item import TripItem

__all__ = [
    'db',
    'Source', 'Site', 'Museum', 'Designation',
    'AppUser', 'SiteCoord', 'Photo', 'Checkin', 'SiteIntro',
    'Trip', 'TripItem',
]
