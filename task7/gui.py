import sys
import os
import csv
import time
import serial
from datetime import datetime

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout,
    QTableWidget, QTableWidgetItem, QTextEdit, QMessageBox
)
from PyQt6.QtGui import QFont


SERIAL_PORT = "COM12"
BAUD_RATE = 115200

CSV_FILE = os.path.join(os.path.dirname(__file__), "tags.csv")
CSV_FIELDS = ["id", "uid", "first_seen", "last_seen", "scan_count"]


def csv_init():
    if not os.path.exists(CSV_FILE):
        with open(CSV_FILE, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(CSV_FIELDS)


def read_tags():
    if not os.path.exists(CSV_FILE):
        return []

    rows = []
    with open(CSV_FILE, "r", newline="", encoding="utf-8") as f: # utf-8 to handle any character
        for row in csv.DictReader(f):
            row["id"] = int(row["id"])
            row["scan_count"] = int(row["scan_count"]) #CSV files stores everything as a text, that is why conversion is required
            rows.append(row)

    return rows


def write_tags(rows):
    with open(CSV_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def record_tag(uid):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rows = read_tags()

    for row in rows: # WHAT DO WE MEAN BY ROW IN ROWS
        if row["uid"] == uid:
            row["last_seen"] = now
            row["scan_count"] += 1
            write_tags(rows)
            return "UPDATED"

    next_id = max((row["id"] for row in rows), default=0) + 1 # new ID for new UID

    rows.append({
        "id": next_id,
        "uid": uid,
        "first_seen": now,
        "last_seen": now,
        "scan_count": 1
    })

    write_tags(rows)
    return "NEW"


class SerialThread(QThread): #QThread runs the serial readings in the background to avoid freezing of the window, main thread runs the GUI (window, button, tables)
    line_received = pyqtSignal(str) # lines sent by Arduino
    connection_status = pyqtSignal(str)

    def run(self):
        while True: # the serial thread always listens in the background
            try:
                self.connection_status.emit(f"Trying {SERIAL_PORT} @ {BAUD_RATE}...")
                ser = serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=1)
                time.sleep(2) # wait 2 seconds for Arduino to finish resettings

                self.connection_status.emit("CONNECTED")

                while True:
                    raw = ser.readline().decode("utf-8", errors="ignore").strip() # converts raw bytes to a readable string 
                    if raw:
                        self.line_received.emit(raw)

            except Exception as e:
                self.connection_status.emit(f"DISCONNECTED: {e}")
                time.sleep(2)


class Lab7GUI(QWidget):
    def __init__(self):
        super().__init__()

        csv_init()

        self.setWindowTitle("Lab 7 - RFID Security System GUI")
        self.setGeometry(200, 100, 950, 650)

        self.state_label = QLabel("State: DISCONNECTED")
        self.state_label.setFont(QFont("Arial", 16, QFont.Weight.Bold))

        self.connection_label = QLabel("Serial: Not connected")
        self.last_tag_label = QLabel("Last Tag: ---")

        self.event_log = QTextEdit() # scrollable text at the bottom
        self.event_log.setReadOnly(True)

        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels([
            "ID", "UID", "First Seen", "Last Seen", "Scan Count"
        ])

        self.clear_button = QPushButton("Clear Database")
        self.clear_button.clicked.connect(self.clear_database)

        top_layout = QHBoxLayout()
        top_layout.addWidget(self.state_label)
        top_layout.addStretch()
        top_layout.addWidget(self.connection_label)

        main_layout = QVBoxLayout()
        main_layout.addLayout(top_layout)
        main_layout.addWidget(self.last_tag_label)
        main_layout.addWidget(QLabel("RFID Database:"))
        main_layout.addWidget(self.table)
        main_layout.addWidget(self.clear_button)
        main_layout.addWidget(QLabel("Live Serial Events:"))
        main_layout.addWidget(self.event_log)

        self.setLayout(main_layout) # setlayout is appling all the main layouts to the window

        self.load_table() # scanned before the thread, because you might already have a data from previous sessions

        self.serial_thread = SerialThread()
        self.serial_thread.line_received.connect(self.handle_serial_line) #processes Arudino messages
        self.serial_thread.connection_status.connect(self.update_connection)
        self.serial_thread.start() # start tells to run it in the background unlike run() which would run it in the main thread

    def update_connection(self, status):
        self.connection_label.setText(f"Serial: {status}")

        if status == "CONNECTED":
            self.state_label.setText("State: CONNECTED") #settext= erases last message

    def add_event(self, message): # every message from Arduino added here
        now = datetime.now().strftime("%H:%M:%S")
        self.event_log.insertPlainText(f"[{now}] {message}\n") #insertPlaintext = add to exsiting   
        self.event_log.moveCursor(self.event_log.textCursor().MoveOperation.End) #automatic scroll 

    def handle_serial_line(self, raw):
        print("RX:", raw)
        self.add_event(raw)

        if raw.startswith("STATE:"):
            state = raw.split(":", 1)[1]
            self.state_label.setText(f"State: {state}")

        elif raw.startswith("TAG:"):
            uid = raw.split(":", 1)[1].upper()
            action = record_tag(uid)
            self.last_tag_label.setText(f"Last Tag: {uid} ({action})")
            self.add_event(f"Tag {uid} saved as {action}")
            self.load_table() # new data added, table should be refreshed

        elif raw.startswith("CODE_SET:"):
            self.add_event("Lock code was set")

        elif raw == "UNLOCK_OK":
            self.add_event("Unlock successful")

        elif raw == "UNLOCK_FAIL":
            self.add_event("Unlock failed")

        elif raw == "READY":
            self.add_event("Arduino ready")

        elif raw == "INPUT_CLEARED":
            self.add_event("Input cleared")

        elif raw == "RELOCK":
            self.add_event("System re-locked")

    def load_table(self):
        rows = read_tags()
        rows.sort(key=lambda row: row["last_seen"], reverse=True)

        self.table.setRowCount(len(rows))

        for row_index, row in enumerate(rows):
            self.table.setItem(row_index, 0, QTableWidgetItem(str(row["id"]))) #convert back to str
            self.table.setItem(row_index, 1, QTableWidgetItem(row["uid"]))
            self.table.setItem(row_index, 2, QTableWidgetItem(row["first_seen"]))
            self.table.setItem(row_index, 3, QTableWidgetItem(row["last_seen"]))
            self.table.setItem(row_index, 4, QTableWidgetItem(str(row["scan_count"]))) #convert back to str

        self.table.resizeColumnsToContents()

    def clear_database(self): # for safety reasons
        confirm = QMessageBox.question(
            self,
            "Clear Database",
            "Are you sure you want to clear all scanned RFID tags?"
        )

        if confirm == QMessageBox.StandardButton.Yes:
            write_tags([])
            self.load_table()
            self.add_event("Database cleared")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = Lab7GUI()
    window.show()
    sys.exit(app.exec())