"""Local-only, interactive first administrator setup. Run from backend/."""
from getpass import getpass
from uuid import uuid4

from app.models.database import get_engine, get_session_local
from app.models.user import User
from app.services.auth import hash_password
from app.services.governance import Audit


def bootstrap(db, username, password):
    if not 3 <= len(username) <= 50 or len(password) < 12 or len(password.encode()) > 72:
        raise ValueError('用户名需 3–50 字，密码至少 12 字且不超过 72 字节')
    if db.query(User).filter_by(role='admin').first():
        raise ValueError('已有管理员，请通过管理界面分配权限')
    if db.query(User).filter_by(username=username).first():
        raise ValueError('用户名已存在，请使用新用户名')
    user = User(username=username, hashed_password=hash_password(password), role='admin')
    db.add(user)
    db.flush()
    db.add(Audit(target=user.id, operation='local.bootstrap', trace=uuid4().hex,
                 status=200, events='admin_created'))
    db.commit()


if __name__ == '__main__':
    for model in (User, Audit):
        model.__table__.create(get_engine(), checkfirst=True)
    name = input('新管理员用户名：').strip()
    secret = getpass('密码：')
    if secret != getpass('确认密码：'):
        raise SystemExit('两次密码不一致')
    with get_session_local()() as session:
        try:
            bootstrap(session, name, secret)
        except ValueError as exc:
            raise SystemExit(str(exc))
    print('管理员账号已创建')
