"""坐标表 site_coord —— 本组新建，数据来自高德 POI 采集（GCJ-02）。

基础数据没有坐标，这一张表就是补这个维度。
校验：纬度 38~40、经度 113~117，超出说明写反了或查错了城市。
"""
from extensions import db


class SiteCoord(db.Model):
    __tablename__ = 'site_coord'

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(db.Integer, db.ForeignKey('site.id'), nullable=False, unique=True)
    lat = db.Column(db.Numeric(10, 6), nullable=False)
    lng = db.Column(db.Numeric(10, 6), nullable=False)
    map_source = db.Column(db.String(30), nullable=False, default='高德地图')
    match_level = db.Column(db.String(20))       # exact | fuzzy | geocode
    poi_name = db.Column(db.String(100))         # 高德返回的 POI 名称
    poi_address = db.Column(db.String(200))      # 高德返回的地址
    note = db.Column(db.String(255))             # 采集备注（如"仅到县区"）
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.now())

    def __repr__(self):
        return f'<SiteCoord site={self.site_id} {self.lat},{self.lng}>'
