"""参观计划候选 / 排程项模型（trip_item 表，字段与 db/trip.sql、SPEC §3.2 一一对应）。

status：candidate 候选库中待排；scheduled 已排入计划；removed 已从候选库移除（再次添加时恢复 candidate）。
同一行程同一文物只保留一行（唯一键 uk_trip_site）。
"""
from extensions import db


class TripItem(db.Model):
    __tablename__ = 'trip_item'
    __table_args__ = (db.UniqueConstraint('trip_id', 'site_id', name='uk_trip_site'),)

    item_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    trip_id = db.Column(db.Integer, db.ForeignKey('trip.trip_id', ondelete='CASCADE'), nullable=False)
    site_id = db.Column(db.Integer, db.ForeignKey('site.id', ondelete='CASCADE'), nullable=False)
    status = db.Column(db.Enum('candidate', 'scheduled', 'removed'), nullable=False, default='candidate')
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.now())
