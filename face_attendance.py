"""Local webcam recognition and attendance export. No images are persisted."""
from __future__ import annotations
import os
from pathlib import Path
from datetime import datetime
import cv2
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
TRAINING = ROOT / 'Training_images'
OUTPUT = ROOT / 'output'
EXTENSIONS = {'.jpg', '.jpeg', '.png'}


def load_known_faces(folder=TRAINING):
    """Return aligned names and face encodings; skip invalid images."""
    import face_recognition
    names, encodings = [], []
    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    for file in sorted(folder.iterdir()):
        if not file.is_file() or file.suffix.lower() not in EXTENSIONS:
            continue
        image = cv2.imdecode(np.fromfile(file, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            print(f'Skipping unreadable image: {file.name}')
            continue
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        found = face_recognition.face_encodings(rgb)
        if len(found) != 1:
            print(f'Skipping {file.name}: expected exactly one face, got {len(found)}')
            continue
        names.append(file.stem)
        encodings.append(found[0])
    return names, encodings


def create_report(attendance, names, when=None, folder=OUTPUT):
    """Create a timestamped two-sheet XLSX; returns path."""
    when = when or datetime.now()
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    day = when.strftime('%Y-%m-%d')
    present = [{'Name': name, 'Date': day, 'Time': time} for name, time in attendance.items()]
    absent = [{'Name': name, 'Date': day, 'Time': 'Not Available'} for name in names if name not in attendance]
    dest = folder / f'Attendance_{when:%Y%m%d_%H%M%S_%f}.xlsx'
    with pd.ExcelWriter(dest, engine='openpyxl') as writer:
        pd.DataFrame(present, columns=['Name', 'Date', 'Time']).to_excel(writer, sheet_name='Attendees', index=False)
        pd.DataFrame(absent, columns=['Name', 'Date', 'Time']).to_excel(writer, sheet_name='Absentees', index=False)
    return dest


def run_attendance(known_faces=None, display_names=None, on_frame=None, stop_event=None):
    """Runs locally; press q to finish. Return report path."""
    import face_recognition
    names, encodings = known_faces if known_faces is not None else load_known_faces()
    if not encodings:
        raise RuntimeError('No valid training images. Add consented single-face images to Training_images/.')
    camera = cv2.VideoCapture(int(os.getenv('CAMERA_INDEX', '0')))
    if not camera.isOpened():
        camera.release()
        raise RuntimeError('Cannot access webcam. Check permissions and camera connection.')
    attendance = {}
    captured_frame = False
    tolerance = float(os.getenv('FACE_MATCH_TOLERANCE', '0.48'))
    try:
        while stop_event is None or not stop_event.is_set():
            ok, frame = camera.read()
            if not ok:
                raise RuntimeError('Webcam frame capture failed.')
            captured_frame = True
            small = cv2.resize(frame, (0, 0), fx=0.25, fy=0.25)
            rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
            locations = face_recognition.face_locations(rgb)
            current = face_recognition.face_encodings(rgb, locations)
            for encoding, (top, right, bottom, left) in zip(current, locations):
                distances = face_recognition.face_distance(encodings, encoding)
                index = int(np.argmin(distances))
                name = 'Unknown'
                if distances[index] <= tolerance:
                    name = names[index]
                    attendance.setdefault(name, datetime.now().strftime('%H:%M:%S'))
                top, right, bottom, left = (v * 4 for v in (top, right, bottom, left))
                cv2.rectangle(frame, (left, top), (right, bottom), (32, 190, 130), 2)
                cv2.putText(frame, display_names.get(name, str(name)) if display_names else str(name), (left, max(20, top - 8)), cv2.FONT_HERSHEY_SIMPLEX, .65, (32, 190, 130), 2)
            if on_frame is not None:
                on_frame(frame)
            else:
                cv2.imshow('Attendance | Press q to finish', frame)
                if cv2.waitKey(1) & 0xFF == ord('q'):
                    break
    finally:
        camera.release()
        if on_frame is None:
            cv2.destroyAllWindows()
    if on_frame is not None and not captured_frame:
        raise RuntimeError('توقفت الجلسة قبل التقاط أول صورة. لم يُسجّل حضور أو غياب.')
    if known_faces is not None:
        return attendance
    return create_report(attendance, names)


if __name__ == '__main__':
    print(f'Attendance report: {run_attendance()}')

