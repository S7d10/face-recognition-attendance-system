import tempfile
import unittest
from pathlib import Path
from datetime import datetime
from openpyxl import load_workbook
from face_attendance import create_report

class ReportTests(unittest.TestCase):
    def test_present_and_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = create_report({'Person_01': '09:30:00'}, ['Person_01', 'Person_02'], datetime(2026, 11, 19, 10), Path(tmp))
            wb = load_workbook(report, read_only=True)
            self.assertEqual(wb.sheetnames, ['Attendees', 'Absentees'])
            self.assertEqual(wb['Attendees']['A2'].value, 'Person_01')
            self.assertEqual(wb['Absentees']['A2'].value, 'Person_02')
            wb.close()

if __name__ == '__main__':
    unittest.main()
