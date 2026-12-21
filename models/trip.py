"""参观计划行程模型（trip 表，字段与 db/trip.sql、SPEC §3.2 一一对应）。"""
from extensions import db


class Trip(db.Model):
    __tablename__ = 'trip'

    trip_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('app_user.id', ondelete='CASCADE'), nullable=False)
    title = db.Column(db.String(100), nullable=False, default='我的参观计划')
    origin_key = db.Column(db.String(20), nullable=False, default='gov')
    origin_name = db.Column(db.String(50), nullable=False, default='保定市人民政府')
    days = db.Column(db.SmallInteger, nullable=False, default=1)
    start_time = db.Column(db.String(5), nullable=False, default='09:00')
    end_time = db.Column(db.String(5), nullable=False, default='18:00')
    pace = db.Column(db.Enum('relaxed', 'normal', 'packed'), nullable=False, default='normal')
    mode = db.Column(db.Enum('driving', 'walking'), nullable=False, default='driving')
    scope = db.Column(db.Enum('global', 'candidate'), nullable=False, default='global')
    only_national = db.Column(db.Boolean, nullable=False, default=False)
    prefer_intro = db.Column(db.Boolean, nullable=False, default=False)
    plan_json = db.Column(db.Text, nullable=True)
    share_token = db.Column(db.String(32), unique=True, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.now())
    updated_at = db.Column(db.DateTime, nullable=False, server_default=db.func.now(),
                           onupdate=db.func.now())

    items = db.relationship('TripItem', backref='trip', cascade='all, delete-orphan')
