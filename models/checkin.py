"""打卡表 checkin —— 本组新建。

验收第 16 条：日期不晚于今天、感想有字数上限、可选一张照片。
验收第 18 条：删除必须校验归属（user_id == session['user_id']）。
验收第 19 条：足迹按 visit_date 排序，不是按 id。
"""
from extensions import db


class Checkin(db.Model):
    __tablename__ = 'checkin'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('app_user.id'), nullable=False)
    site_id = db.Column(db.Integer, db.ForeignKey('site.id'), nullable=False)
    visit_date = db.Column(db.Date, nullable=False)
    note = db.Column(db.Text)
    # 打卡随手拍：直接存相对路径（static/ 下），与 admin 维护的正式照片表 photo 分开，
    # 因为 photo 表要求 source_id 必填（验收第 22 条），而普通用户说不清出处。
    photo_path = db.Column(db.String(255))
    photo_id = db.Column(db.Integer, db.ForeignKey('photo.id'))
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.now())

    site = db.relationship('Site', backref='checkins')
    photo = db.relationship('Photo', backref='checkins')

    def __repr__(self):
        return f'<Checkin {self.id} user={self.user_id} site={self.site_id}>'
