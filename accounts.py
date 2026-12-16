import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import date, timedelta
from pathlib import Path

from fastapi import HTTPException, Request

BASE = Path(__file__).resolve().parent
ENV_FILE = BASE / '.env'


def load_env(path=ENV_FILE):
    """Read KEY=VALUE lines from .env into the environment (values already set win)."""
    if not path.exists():
        return
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def set_env_values(values, path=ENV_FILE):
    """Write or replace KEY=VALUE lines in .env, keeping every other line as it is."""
    lines = path.read_text(encoding='utf-8-sig').splitlines() if path.exists() else []
    done = set()
    for i, line in enumerate(lines):
        key = line.split('=', 1)[0].strip()
        if '=' in line and not line.lstrip().startswith('#') and key in values:
            lines[i] = f'{key}={values[key]}'
            done.add(key)
    lines += [f'{k}={v}' for k, v in values.items() if k not in done]
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    for k, v in values.items():
        os.environ[k] = v


load_env()
DB = Path(os.getenv('DATABASE_FILE') or BASE / 'attendance.sqlite3')
if not DB.is_absolute():
    DB = BASE / DB
COOKIE = 'attendance_session'
SESSION_SECONDS = int(float(os.getenv('SESSION_HOURS', '8')) * 3600)


@contextmanager
def database():
    with closing(sqlite3.connect(DB)) as connection, connection:
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys = ON')
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL, password TEXT NOT NULL,
                role TEXT NOT NULL, photo BLOB, encoding BLOB
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
                expires INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS records (
                user_id INTEGER NOT NULL REFERENCES users(id),
                day TEXT NOT NULL, arrival TEXT, location TEXT NOT NULL,
                PRIMARY KEY (user_id, day)
            );
            CREATE TABLE IF NOT EXISTS photo_reviews (
                user_id INTEGER PRIMARY KEY REFERENCES users(id),
                status TEXT NOT NULL CHECK (status IN ('pending','approved','rejected')),
                version TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS departures (
                user_id INTEGER NOT NULL, day TEXT NOT NULL, departure TEXT NOT NULL,
                location TEXT NOT NULL, PRIMARY KEY (user_id, day),
                FOREIGN KEY (user_id, day) REFERENCES records(user_id, day)
            );
        """)
        yield connection


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768,
                            r=8, p=1, maxmem=64 * 1024 * 1024)
    return salt + ':' + digest.hex()


def verify_password(password, stored):
    return hmac.compare_digest(password_hash(password, stored.split(':')[0]), stored)


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(request: Request):
    token = request.cookies.get(COOKIE, '')
    with database() as db:
        return db.execute("""
            SELECT users.id, users.name, users.role FROM users
            JOIN sessions ON sessions.user_id = users.id
            WHERE token = ? AND expires > ? AND users.role IN ('admin', 'employee')
        """, (token_digest(token), int(time.time()))).fetchone()


def admin_required(request: Request):
    user = current_user(request)
    if user is None or user['role'] != 'admin':
        raise HTTPException(403, 'يلزم تسجيل الدخول بحساب المسؤول')
    return user


def weekly_records(db, user_id=None):
    today = date.today()
    args = [(today - timedelta(days=(today.weekday() + 1) % 7)).isoformat(),
            today.isoformat()]
    query = """
        SELECT records.*, users.name, departures.departure,
               departures.location AS departure_location
        FROM records JOIN users ON users.id = records.user_id
        LEFT JOIN departures ON departures.user_id = records.user_id AND departures.day = records.day
        WHERE records.day BETWEEN ? AND ?
    """
    if user_id is not None:
        query += ' AND records.user_id = ?'
        args.append(user_id)
    return db.execute(query + ' ORDER BY records.day DESC, name', args).fetchall()


def has_admin():
    with database() as db:
        return db.execute("SELECT 1 FROM users WHERE role = 'admin'").fetchone() is not None


def sync_admin():
    """Keep the administrator account in .env and in the database the same.

    .env holds ADMIN_USERNAME, ADMIN_NAME and ADMIN_PASSWORD_HASH (never the plain password).
    Returns True when an administrator account is ready.
    """
    username = os.getenv('ADMIN_USERNAME', '').strip().casefold()
    name = os.getenv('ADMIN_NAME', '').strip() or username
    stored = os.getenv('ADMIN_PASSWORD_HASH', '').strip()
    with database() as db:
        if username and ':' in stored:
            row = db.execute('SELECT id, role FROM users WHERE username = ?', (username,)).fetchone()
            if row is None:
                db.execute('INSERT INTO users(username,name,password,role) VALUES (?,?,?,?)',
                           (username, name, stored, 'admin'))
            elif row['role'] == 'admin':
                db.execute('UPDATE users SET name = ?, password = ? WHERE id = ?', (name, stored, row['id']))
            else:
                raise SystemExit(f'"{username}" in .env belongs to an employee account. Choose another ADMIN_USERNAME.')
            return True
        admin = db.execute("SELECT username, name, password FROM users WHERE role = 'admin' ORDER BY id LIMIT 1").fetchone()
    if admin is not None:  # an admin made before .env existed: copy it into .env
        set_env_values({'ADMIN_USERNAME': admin['username'], 'ADMIN_NAME': admin['name'],
                        'ADMIN_PASSWORD_HASH': admin['password']})
        return True
    return False


def set_admin():
    """Ask for the administrator details and save them to .env and the database."""
    from getpass import getpass
    username = input('Admin username: ').strip().casefold()
    name = input('Admin display name: ').strip()
    password = getpass('Password (12 or more characters, hidden while typing): ')
    if not username or not name or not 12 <= len(password) <= 128:
        raise SystemExit('Invalid admin details: fill every field and use 12 or more characters.')
    with database() as db:
        taken = db.execute("SELECT 1 FROM users WHERE username = ? AND role != 'admin'", (username,)).fetchone()
    if taken:
        raise SystemExit('That username belongs to an employee account. Choose another one.')
    old = os.getenv('ADMIN_USERNAME', '').strip().casefold()
    set_env_values({'ADMIN_USERNAME': username, 'ADMIN_NAME': name, 'ADMIN_PASSWORD_HASH': password_hash(password)})
    if old and old != username:
        with database() as db:
            db.execute("UPDATE users SET username = ? WHERE username = ? AND role = 'admin'", (username, old))
    sync_admin()
    print('Administrator account saved in .env and in the database.')


if __name__ == '__main__':
    import sys
    if '--ensure-admin' in sys.argv:
        if sync_admin():
            print(f"Administrator account ready: {os.getenv('ADMIN_USERNAME')}")
            raise SystemExit(0)
        print('No administrator account yet. Create it now:')
    set_admin()
