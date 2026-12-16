from pathlib import Path
from datetime import date, datetime, timedelta, timezone
import secrets
import sqlite3
import threading
import time
from urllib.parse import parse_qs, urlsplit

import cv2
import numpy as np
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from accounts import (COOKIE, SESSION_SECONDS, admin_required, current_user, database, password_hash,
                      token_digest, verify_password, weekly_records)
from face_attendance import create_report, run_attendance

BASE = Path(__file__).resolve().parent
app = FastAPI(title='Smart Attendance')
app.mount('/static', StaticFiles(directory=str(BASE / 'static')), name='static')
templates = Jinja2Templates(directory=str(BASE / 'templates'))
RIYADH = timezone(timedelta(hours=3))
state = {'status': 'idle', 'report': None, 'error': None, 'stop_at': None}
lock = threading.Lock()
stop_event = threading.Event()
latest_frame = None


@app.middleware('http')
async def check_origin(request, call_next):
    if request.method == 'POST':
        origin = request.headers.get('origin') or request.headers.get('referer', '')
        local = request.url
        source = urlsplit(origin)
        if (source.scheme, source.netloc) != (local.scheme, local.netloc):
            from fastapi.responses import PlainTextResponse
            return PlainTextResponse('Invalid request origin', status_code=403)
    return await call_next(request)


async def read_body(request, limit):
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise HTTPException(413, 'حجم الطلب أكبر من المسموح')
    return bytes(body)


async def credentials(request):
    values = parse_qs((await read_body(request, 8192)).decode('ascii', errors='replace'))
    username = values.get('username', [''])[0].strip().casefold()
    password = values.get('password', [''])[0]
    name = values.get('name', [''])[0].strip()
    return username, password, name, values.get('role', [''])[0]


def publish_frame(frame):
    global latest_frame
    ok, encoded = cv2.imencode('.jpg', frame)
    if ok:
        with lock:
            latest_frame = encoded.tobytes()


def worker(location, mode="arrival", session_stop=None, deadline=None):
    when = datetime.now(RIYADH)
    session_stop = session_stop if session_stop is not None else threading.Event()
    timer = None
    try:
        if deadline is not None:
            seconds = max(0, (deadline - datetime.now(RIYADH)).total_seconds())
            timer = threading.Timer(seconds, session_stop.set)
            timer.daemon = True
            timer.start()
        with database() as db:
            employees = db.execute("""
                SELECT users.id, users.name, users.encoding FROM users
                JOIN photo_reviews ON photo_reviews.user_id = users.id
                WHERE users.role = 'employee' AND users.encoding IS NOT NULL
                  AND photo_reviews.status = 'approved'
            """).fetchall()
        if not employees:
            raise RuntimeError('اعتمد صورة موظف واحد على الأقل قبل تشغيل الكاميرا.')
        ids = [row['id'] for row in employees]
        encodings = [np.frombuffer(row['encoding'], dtype=np.float64) for row in employees]
        matched = run_attendance(
            (ids, encodings), {row['id']: row['name'] for row in employees},
            on_frame=publish_frame, stop_event=session_stop,
        )
        with database() as db:
            db.execute('BEGIN IMMEDIATE')
            active = {row['id'] for row in db.execute("SELECT id FROM users WHERE role = 'employee'")}
            ids = [user_id for user_id in ids if user_id in active]
            if mode == 'departure':
                db.executemany("""
                    INSERT INTO departures(user_id, day, departure, location)
                    SELECT user_id, day, ?, ? FROM records
                    WHERE user_id = ? AND day = ? AND arrival IS NOT NULL
                    ON CONFLICT(user_id, day) DO UPDATE SET
                        departure = excluded.departure, location = excluded.location
                    WHERE excluded.departure > departures.departure
                """, [(clock, location, user_id, when.date().isoformat())
                      for user_id, clock in matched.items() if user_id in active])
            else:
                db.executemany("""
                INSERT INTO records(user_id, day, arrival, location) VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id, day) DO UPDATE SET
                    arrival = excluded.arrival, location = excluded.location
                WHERE records.arrival IS NULL AND excluded.arrival IS NOT NULL
            """, [(i, when.date().isoformat(), matched.get(i), location) for i in ids])
        with lock:
            state.update(status='completed', report=when.date().isoformat(), error=None, stop_at=None)
    except Exception as exc:
        with lock:
            state.update(status='error', report=None, error=str(exc), stop_at=None)
    finally:
        if timer is not None:
            timer.cancel()


@app.get('/')
def home(request: Request):
    user = current_user(request)
    if user is not None:
        with database() as db:
            admin = user['role'] == 'admin'
            rows = weekly_records(db, None if admin else user['id'])
            employees = db.execute("""
                SELECT users.id, users.name, users.username, users.photo IS NOT NULL AS enrolled,
                       COALESCE(photo_reviews.status,
                           CASE WHEN users.photo IS NULL THEN 'missing' ELSE 'pending' END) AS photo_status,
                       COALESCE(photo_reviews.version, '') AS photo_version
                FROM users LEFT JOIN photo_reviews ON photo_reviews.user_id = users.id
                WHERE users.role = 'employee' ORDER BY users.name
            """).fetchall() if admin else []
            photo_info = db.execute("""
                SELECT users.photo IS NOT NULL AS enrolled, COALESCE(photo_reviews.status,
                       CASE WHEN users.photo IS NULL THEN 'missing' ELSE 'pending' END) AS photo_status
                FROM users LEFT JOIN photo_reviews ON photo_reviews.user_id = users.id
                WHERE users.id = ?
            """, (user['id'],)).fetchone() if not admin else None
        present = sum(row['arrival'] is not None for row in rows)
        return templates.TemplateResponse(request=request, name='accounts.html', context={
            'user': user, 'rows': rows, 'employees': employees,
            'photo_info': photo_info, 'present': present, 'absent': len(rows) - present,
        })
    return templates.TemplateResponse(request=request, name='accounts.html')


@app.get('/project')
def project_page():
    return FileResponse(BASE / 'static' / 'project.html', media_type='text/html')


def create_employee(username, password, name):
    if not (3 <= len(username) <= 64 and 1 <= len(name) <= 100 and 12 <= len(password) <= 128):
        raise HTTPException(400, 'تحقق من الاسم واسم المستخدم وطول كلمة المرور (١٢ حرفًا على الأقل)')
    with database() as db:
        try:
            db.execute('INSERT INTO users(username,name,password,role) VALUES (?,?,?,?)',
                       (username, name, password_hash(password), 'employee'))
        except sqlite3.IntegrityError:
            raise HTTPException(409, 'اسم المستخدم مسجّل من قبل')


@app.post('/register')
async def register(request: Request):
    username, password, name, _ = await credentials(request)
    create_employee(username, password, name)
    return RedirectResponse('/?registered=1', 303)


@app.post('/login')
async def login(request: Request):
    username, password, _, role = await credentials(request)
    with database() as db:
        user = db.execute("SELECT * FROM users WHERE username = ? AND role IN ('admin','employee')", (username,)).fetchone()
        if not user or not 12 <= len(password) <= 128 or not verify_password(password, user['password']):
            return RedirectResponse('/?login_error=credentials', 303)
        if role and role != user['role']:
            return RedirectResponse('/?login_error=role', 303)
        token = secrets.token_urlsafe(32)
        db.execute('DELETE FROM sessions WHERE expires <= ?', (int(time.time()),))
        db.execute('INSERT INTO sessions VALUES (?, ?, ?)',
                   (token_digest(token), user['id'], int(time.time()) + SESSION_SECONDS))
    response = RedirectResponse('/', 303)
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite='lax',
                        secure=request.url.scheme == 'https')
    return response


@app.post('/logout')
def logout(request: Request):
    with database() as db:
        db.execute('DELETE FROM sessions WHERE token = ?',
                   (token_digest(request.cookies.get(COOKIE, '')),))
    response = RedirectResponse('/', 303)
    response.delete_cookie(COOKIE)
    return response


def set_photo_status(db, user_id, status):
    db.execute("""
        INSERT INTO photo_reviews(user_id,status,version) VALUES (?,?,?)
        ON CONFLICT(user_id) DO UPDATE SET status=excluded.status, version=excluded.version
    """, (user_id, status, secrets.token_hex(16)))


async def save_employee_photo(request, user_id, status):
    import face_recognition

    with database() as db:
        employee = db.execute("SELECT id FROM users WHERE id = ? AND role = 'employee'", (user_id,)).fetchone()
    if employee is None:
        raise HTTPException(404, 'حساب الموظف غير موجود')
    if request.headers.get('content-type') not in {'image/jpeg', 'image/png'}:
        raise HTTPException(415, 'اختر صورة JPG أو PNG')
    body = await read_body(request, 4 * 1024 * 1024)
    try:
        image = cv2.imdecode(np.frombuffer(body, dtype=np.uint8), cv2.IMREAD_COLOR) if body else None
    except cv2.error:
        image = None
    if image is None:
        raise HTTPException(400, 'تعذرت قراءة الصورة')
    height, width = image.shape[:2]
    scale = min(1, 960 / max(height, width))
    if scale < 1:
        image = cv2.resize(image, (max(1, int(width * scale)), max(1, int(height * scale))))
    found = face_recognition.face_encodings(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    if len(found) != 1:
        raise HTTPException(400, 'اختر صورة فيها وجه واحد واضح')
    ok, jpeg = cv2.imencode('.jpg', image)
    if not ok:
        raise HTTPException(400, 'تعذر حفظ الصورة')
    with database() as db:
        saved = db.execute("""
            UPDATE users SET photo = ?, encoding = ? WHERE id = ? AND role = 'employee'
        """, (jpeg.tobytes(), found[0].tobytes(), user_id))
        if saved.rowcount != 1:
            raise HTTPException(404, 'حساب الموظف غير موجود')
        set_photo_status(db, user_id, status)
    return {'status': status}


@app.post('/photo')
async def photo(request: Request):
    user = current_user(request)
    if not user or user['role'] != 'employee':
        raise HTTPException(403, 'يلزم تسجيل الدخول بحساب موظف')
    return await save_employee_photo(request, user['id'], 'pending')


@app.post('/employee-photo/{user_id}')
async def set_employee_photo(user_id: int, request: Request, admin=Depends(admin_required)):
    return await save_employee_photo(request, user_id, 'approved')


@app.post('/employee-photo/{user_id}/review')
async def review_employee_photo(user_id: int, request: Request, admin=Depends(admin_required)):
    fields = parse_qs((await read_body(request, 1024)).decode('ascii', errors='replace'))
    action = fields.get('action', [''])[0]
    version = fields.get('version', [''])[0]
    if action not in {'approve', 'remove'}:
        raise HTTPException(400, 'اختر اعتماد الصورة أو حذفها')
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute("""
            SELECT COALESCE(photo_reviews.version, '') AS version
            FROM users LEFT JOIN photo_reviews ON photo_reviews.user_id = users.id
            WHERE users.id = ? AND users.role = 'employee' AND users.photo IS NOT NULL
        """, (user_id,)).fetchone()
        if row is None or row['version'] != version:
            raise HTTPException(409, 'تغيّرت الصورة. حدّث الصفحة وراجع الصورة الحالية.')
        if action == 'remove':
            db.execute('UPDATE users SET photo=NULL, encoding=NULL WHERE id=?', (user_id,))
        next_status = 'approved' if action == 'approve' else 'rejected'
        set_photo_status(db, user_id, next_status)
    return {'status': next_status}


@app.post('/employees/{user_id}/delete')
def delete_employee(user_id: int, admin=Depends(admin_required)):
    with database() as db:
        deleted = db.execute("""
            UPDATE users SET role = 'deleted', username = ?, password = '', photo = NULL, encoding = NULL
            WHERE id = ? AND role = 'employee'
        """, ('deleted-' + secrets.token_hex(24), user_id))
        if deleted.rowcount != 1:
            raise HTTPException(404, 'حساب الموظف غير موجود')
        db.execute('DELETE FROM sessions WHERE user_id = ?', (user_id,))
        db.execute('DELETE FROM photo_reviews WHERE user_id = ?', (user_id,))
    return {'status': 'deleted'}


@app.get('/employee-photo/{user_id}')
def employee_photo(user_id: int, request: Request):
    user = current_user(request)
    if user is None or (user['role'] != 'admin' and user['id'] != user_id):
        raise HTTPException(403, 'الصورة خاصة')
    with database() as db:
        row = db.execute("SELECT photo FROM users WHERE id = ? AND role = 'employee'", (user_id,)).fetchone()
    if row is None or row['photo'] is None:
        raise HTTPException(404, 'لم تُرفع صورة لهذا الحساب')
    return Response(row['photo'], media_type='image/jpeg', headers={'Cache-Control': 'private, no-store'})


@app.get('/camera')
def camera(request: Request, admin=Depends(admin_required)):
    return RedirectResponse('/#attendance', status_code=303)


def scheduled_stop(value, now=None):
    if not value:
        return None
    try:
        clock = datetime.strptime(value, '%H:%M').time()
    except ValueError:
        raise HTTPException(400, 'أدخل وقت الإيقاف بصيغة ساعة ودقيقة')
    now = now if now is not None else datetime.now(RIYADH)
    deadline = datetime.combine(now.date(), clock, tzinfo=RIYADH)
    if deadline <= now:
        raise HTTPException(400, 'اختر وقت إيقاف متأخرًا عن الوقت الحالي اليوم بتوقيت السعودية')
    return deadline


@app.post('/api/start')
async def start(request: Request, admin=Depends(admin_required)):
    global latest_frame, stop_event
    body = await read_body(request, 2048)
    values = parse_qs(body.decode('utf-8', errors='replace'))
    location = values.get('location', [''])[0].strip()
    mode = values.get('mode', ['arrival'])[0]
    if mode not in {'arrival', 'departure'}:
        raise HTTPException(400, 'اختر الحضور أو الانصراف')
    if len(location) > 100:
        raise HTTPException(400, 'اسم الموقع أطول من ١٠٠ حرف')
    deadline = scheduled_stop(values.get('stop_at', [''])[0])
    with lock:
        if state['status'] == 'running':
            raise HTTPException(409, 'جلسة الكاميرا تعمل بالفعل')
        latest_frame = None
        stop_event = threading.Event()
        state.update(status='running', report=None, error=None,
                     stop_at=deadline.strftime('%H:%M') if deadline else None)
        threading.Thread(target=worker, args=(location or '—', mode, stop_event, deadline),
                         daemon=True).start()
    return {'status': 'running'}


@app.post('/api/stop')
def stop(admin=Depends(admin_required)):
    with lock:
        if state['status'] == 'running':
            stop_event.set()
    return {'status': 'stopping'}


@app.get('/api/frame')
def frame(admin=Depends(admin_required)):
    with lock:
        content = latest_frame if state['status'] == 'running' else None
    if content is None:
        return Response(status_code=204, headers={'Cache-Control': 'no-store'})
    return Response(content, media_type='image/jpeg', headers={'Cache-Control': 'no-store'})


@app.get('/api/status')
def status(admin=Depends(admin_required)):
    with lock:
        return dict(state)


@app.get('/api/report')
def report(admin=Depends(admin_required)):
    with lock:
        day = state['report']
    if not day:
        raise HTTPException(404, 'لا يوجد تقرير لجلسة مكتملة')
    with database() as db:
        rows = db.execute("""
            SELECT users.name, CASE WHEN users.role = 'deleted' THEN NULL ELSE users.username END AS username,
                   records.arrival, records.user_id
            FROM records JOIN users ON users.id = records.user_id WHERE day = ?
        """, (day,)).fetchall()
    names = [f"{row['name']} ({row['username']})" if row['username']
             else f"{row['name']} (موظف سابق #{row['user_id']})" for row in rows]
    arrivals = {name: row['arrival'] for name, row in zip(names, rows) if row['arrival']}
    path = create_report(arrivals, names, when=datetime.combine(date.fromisoformat(day), datetime.now().time()))
    return FileResponse(path, filename=path.name)

