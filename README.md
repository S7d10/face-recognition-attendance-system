# Face Recognition Attendance System

Local graduation-project demo for recording employee arrivals and departures from a webcam. Employees register and submit a reference photo. Administrators approve photos, run attendance sessions, review records, and export Excel reports.

## Screenshots

| Sign in | Admin dashboard |
|---|---|
| ![Sign-in page](docs/screenshots/login.jpg) | ![Admin dashboard](docs/screenshots/admin_dashboard.jpg) |

| Project page (`/project`) |
|---|
| ![Project page](docs/screenshots/project_page.jpg) |

Names and times in the screenshots are fictional sample data.

## Quick start on Windows

Double-click `start.bat`. The first run creates the Python 3.10 environment, installs the libraries and asks you to create the administrator account. Then the dashboard opens at http://127.0.0.1:8000 and the project page at http://127.0.0.1:8000/project. Keep the black window open while you use the system.

## Settings and the administrator account (.env)

Settings live in a `.env` file beside the code, the same way as the Sales AI Platform project. `start.bat` creates it from `.env.example` on the first run. It holds the administrator account (`ADMIN_USERNAME`, `ADMIN_NAME`, `ADMIN_PASSWORD_HASH`; the password is stored as a scrypt hash, never as text), the camera number, the match tolerance, the session length and the database file. To change the administrator name or password, double-click `change-admin.bat`. `.env` is listed in `.gitignore`: keep it out of the repository.

## Windows setup

The prebuilt setup below targets Windows x64 with CPython 3.10. Download and extract the source code, then open PowerShell in the project folder. Use a path with ASCII characters, such as `C:\Projects\attendance`, so dlib can open its model files.

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-windows.txt
.\.venv\Scripts\python.exe -m pip install --no-deps face-recognition==1.3.0
.\.venv\Scripts\python.exe -c "import cv2, face_recognition; print('Setup OK')"
```

If the Python launcher `py` is unavailable, use `python -m venv .venv` after checking that `python --version` reports Python 3.10. The Windows requirements install the third-party [prebuilt dlib package](https://pypi.org/project/dlib-bin/20.0.1.post1/) and the other runtime dependencies. The next command skips dependency resolution for `face-recognition` because it otherwise asks pip for the source distribution under the name `dlib`.

On other platforms, use a virtual environment and `python -m pip install -r requirements.txt`. Building dlib from source can require CMake and a C++ toolchain.

## Run the demo

From the project folder, create the administrator once and start FastAPI:

```powershell
.\.venv\Scripts\python.exe accounts.py
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Open [the local dashboard](http://127.0.0.1:8000) on the computer connected to the webcam.

1. Create an employee account, sign in as that employee, and upload a clear reference image containing one face.
2. Sign in as administrator and approve the photo from the employee panel.
3. Select an arrival or departure session and start the camera. End the session from the dashboard to save the records. A departure requires an arrival on the same day.
4. Download the Excel report and check the **Attendees** and **Absentees** sheets.

## Data and privacy

Use consenting participants and verify records before relying on them. The app uses local SQLite for accounts, employee photos, and attendance. Keep the server on localhost. Keep private images, the database, credentials, and exported reports out of the repository.

Originally developed as a Computer Science graduation project at King Khalid University (2025).

