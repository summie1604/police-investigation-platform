"""Create the first administrator: `python -m scripts.create_admin <username> "<Full Name>"`.

The password is read interactively (or from PIP_ADMIN_PASSWORD for automated installs) and must be
changed at first login.
"""

from __future__ import annotations

import getpass
import os
import sys

from sqlalchemy import select

from app import audit
from app.db import session_scope
from app.models import User
from app.security.passwords import hash_password, password_problems


def main() -> None:
    if len(sys.argv) < 3:
        sys.exit("usage: python -m scripts.create_admin <username> '<Full Name>'")
    username, full_name = sys.argv[1].lower(), sys.argv[2]
    pw = os.environ.get("PIP_ADMIN_PASSWORD") or getpass.getpass("Initial password: ")
    if problems := password_problems(pw, username):
        sys.exit("Password " + "; ".join(problems))
    with session_scope() as db:
        if db.execute(select(User).where(User.username == username)).scalar_one_or_none():
            sys.exit(f"user {username} already exists")
        u = User(username=username, full_name=full_name, role="admin", password_hash=hash_password(pw),
                 must_change_password=True)
        db.add(u)
        db.flush()
        audit.record(db, "user.create", object_type="user", object_id=u.id,
                     details={"username": username, "role": "admin", "via": "create_admin script"})
    print(f"administrator '{username}' created; password change required at first login")


if __name__ == "__main__":
    main()
