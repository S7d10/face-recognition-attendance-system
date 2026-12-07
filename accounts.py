import hashlib
import hmac
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import date, timedelta
from pathlib import Path

from fastapi import HTTPException, Request

DB = Path(__file__).with_name('attendance.sqlite3')
COOKIE = 'attendance_session'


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


if __name__ == '__main__':
    from getpass import getpass

    username = input('Admin username: ').strip().casefold()
    name = input('Admin display name: ').strip()
    password = getpass('Password (12 or more characters): ')
    if not username or not name or not 12 <= len(password) <= 128:
        raise SystemExit('Invalid admin details.')
    with database() as db:
        try:
            db.execute('INSERT INTO users(username,name,password,role) VALUES (?,?,?,?)',
                       (username, name, password_hash(password), 'admin'))
        except sqlite3.IntegrityError:
            raise SystemExit('That username already exists.')



