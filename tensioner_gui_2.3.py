import sys
import socket
import serial
import threading
import time
import json
import os
from PyQt5.QtWidgets import (
    QApplication, QWidget, QLabel, QVBoxLayout, QHBoxLayout, QSlider,
    QComboBox, QCheckBox, QPushButton, QTextEdit, QGroupBox, QProgressBar,
    QDialog, QLineEdit, QFormLayout, QListWidget, QMessageBox, QDialogButtonBox,
    QScrollArea
)
from PyQt5.QtGui import QIcon, QPixmap
from PyQt5.QtCore import Qt, pyqtSignal, pyqtSlot

APP_REVISION = "Rev 2.2"
PROFILE_FILE = "profiles.json"

class TensionerGUI(QWidget):
    log_signal = pyqtSignal(str)
    abg_signal = pyqtSignal(str)
    a_bar_signal = pyqtSignal(int)
    b_bar_signal = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("2-Axis Seat Belt Tensioner (DCS Ready)")
        self.setWindowIcon(QIcon("HiWay.ico"))

        self.last_udp_a = 18
        self.last_udp_b = 18
        self.profiles = self.load_profiles()

        self.log_signal.connect(self.prepend_log)
        self.abg_signal.connect(self.update_abg_label)
        self.a_bar_signal.connect(self.a_bar_update)
        self.b_bar_signal.connect(self.b_bar_update)

        # --- Header bar (logo + revision) ---
        header_layout = QHBoxLayout()
        logo_label = QLabel()

        # Use absolute path to ensure logo loads
        logo_path = os.path.join(os.path.dirname(__file__), "HiWay.png")
        pixmap = QPixmap(logo_path)
        if pixmap.isNull():
            logo_label.setText("[Logo not found]")
        else:
            logo_label.setPixmap(
                pixmap.scaled(128, 128, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
        logo_label.setFixedSize(140, 140)
        header_layout.addWidget(logo_label, alignment=Qt.AlignLeft)

        revision_label = QLabel(APP_REVISION)
        revision_label.setAlignment(Qt.AlignRight | Qt.AlignTop)
        header_layout.addWidget(revision_label)

        # --- Scrollable content area ---
        content_widget = QWidget()
        content_layout = QVBoxLayout(content_widget)

        # --- Status label ---
        self.status_label = QLabel("Status: Waiting for DCS UDP on 127.0.0.1:6000")
        content_layout.addWidget(self.status_label)

        # --- A/B tension bars ---
        ab_layout = QHBoxLayout()
        self.a_bar = QProgressBar()
        self.a_bar.setRange(0, 100)
        self.a_bar.setFormat("A%v")
        self.b_bar = QProgressBar()
        self.b_bar.setRange(0, 100)
        self.b_bar.setFormat("B%v")
        ab_layout.addWidget(self.a_bar)
        ab_layout.addWidget(self.b_bar)
        content_layout.addLayout(ab_layout)

        self.abg_label = QLabel("A=18  B=18  GX=0.00  GY=0.00  GZ=0.00")
        content_layout.addWidget(self.abg_label)

        # --- Profile selector and editor ---
        profile_layout = QHBoxLayout()
        profile_layout.addWidget(QLabel("Profile:"))
        self.profile_selector = QComboBox()
        self.profile_selector.addItems(self.profiles.keys())
        profile_layout.addWidget(self.profile_selector)

        manage_btn = QPushButton("Manage Profiles")
        manage_btn.clicked.connect(self.open_profile_editor)
        profile_layout.addWidget(manage_btn)
        content_layout.addLayout(profile_layout)

        # --- Belt sliders ---
        belt_layout = QHBoxLayout()
        belt_layout.addWidget(QLabel("Left belt"))
        self.left_slider = QSlider(Qt.Horizontal)
        self.left_slider.setRange(0, 100)
        self.left_slider.setValue(18)
        belt_layout.addWidget(self.left_slider)

        belt_layout.addWidget(QLabel("Right belt"))
        self.right_slider = QSlider(Qt.Horizontal)
        self.right_slider.setRange(0, 100)
        self.right_slider.setValue(18)
        belt_layout.addWidget(self.right_slider)
        content_layout.addLayout(belt_layout)

        # --- Serial settings ---
        com_layout = QHBoxLayout()
        com_layout.addWidget(QLabel("COM Port:"))
        self.com_port = QComboBox()
        self.com_port.setEditable(True)
        self.com_port.addItems(["COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8"])
        com_layout.addWidget(self.com_port)

        com_layout.addWidget(QLabel("Baud:"))
        self.baud_rate = QComboBox()
        self.baud_rate.addItems(["9600", "19200", "38400", "57600", "115200"])
        com_layout.addWidget(self.baud_rate)

        self.serial_export = QCheckBox("Enable Serial Export")
        self.delay_chars = QCheckBox("Delay Between Characters")
        com_layout.addWidget(self.serial_export)
        com_layout.addWidget(self.delay_chars)
        content_layout.addLayout(com_layout)

        # --- Test mode toggles ---
        self.test_mode = QCheckBox("Force Test Mode")
        content_layout.addWidget(self.test_mode)

        self.use_gforce_in_test = QCheckBox("Use G-Force Sliders in Test Mode")
        content_layout.addWidget(self.use_gforce_in_test)

        send_test_btn = QPushButton("Send Test Data (from sliders below)")
        self.send_test_btn = send_test_btn
        self.send_test_btn.setEnabled(False)
        self.test_mode.stateChanged.connect(self.toggle_test_button)
        send_test_btn.clicked.connect(self.send_test_data)
        content_layout.addWidget(send_test_btn)
        # --- G-force sliders ---
        gforce_group = QGroupBox("Simulated G-Force Inputs (for testing)")
        gforce_layout = QVBoxLayout()
        self.gforce_sliders = {}

        def make_slider_callback(lbl, ax):
            return lambda val: lbl.setText(f"{ax}={val / 10:.2f}")

        for axis in ["GX", "GY", "GZ"]:
            axis_layout = QHBoxLayout()
            label = QLabel(f"{axis}=0.00")
            slider = QSlider(Qt.Horizontal)
            slider.setRange(-100, 100)
            slider.setValue(0)
            slider.valueChanged.connect(make_slider_callback(label, axis))
            axis_layout.addWidget(QLabel(f"{axis}"))
            axis_layout.addWidget(slider)
            axis_layout.addWidget(label)
            gforce_layout.addLayout(axis_layout)
            self.gforce_sliders[axis] = slider

        gforce_group.setLayout(gforce_layout)
        content_layout.addWidget(gforce_group)

        # --- Log window ---
        self.log_window = QTextEdit()
        self.log_window.setReadOnly(True)
        self.log_window.setPlainText("[Startup] UDP listener will begin shortly…")
        self.log_signal.emit(f"[Startup] Application Revision: {APP_REVISION}")
        content_layout.addWidget(self.log_window)

        # --- Finalize layouts ---
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setWidget(content_widget)

        main_layout = QVBoxLayout()
        main_layout.addLayout(header_layout)   # logo + revision always visible
        main_layout.addWidget(scroll_area)     # rest scrolls if crowded
        self.setLayout(main_layout)

        # Start UDP listener
        self.start_udp_listener()
        self.last_udp_time = time.time()
        self.start_watchdog()

    # --- Profile handling ---
    def open_profile_editor(self):
        editor = ProfileEditor(self.profiles)
        if editor.exec_():
            self.profiles = editor.get_profiles()
            self.save_profiles()
            self.profile_selector.clear()
            self.profile_selector.addItems(self.profiles.keys())

    def load_profiles(self):
        if os.path.exists(PROFILE_FILE):
            try:
                with open(PROFILE_FILE, "r") as f:
                    return json.load(f)
            except Exception as e:
                print(f"Error loading profiles: {e}")
        return {
            "F-16": {"scale": 80, "weights": [1.0, 1.0, 1.0]},
            "UH-1": {"scale": 50, "weights": [0.5, 1.0, 0.2]}
        }

    def save_profiles(self):
        try:
            with open(PROFILE_FILE, "w") as f:
                json.dump(self.profiles, f, indent=2)
        except Exception as e:
            print(f"Error saving profiles: {e}")
    def toggle_test_button(self, state):
        self.send_test_btn.setEnabled(state == Qt.Checked)

    def send_test_data(self):
        if self.test_mode.isChecked():
            if self.use_gforce_in_test.isChecked():
                gx = self.gforce_sliders["GX"].value() / 10
                gy = self.gforce_sliders["GY"].value() / 10
                gz = self.gforce_sliders["GZ"].value() / 10

                profile = self.profile_selector.currentText()
                settings = self.profiles.get(profile, self.profiles["F-16"])
                scale = settings["scale"]
                wx, wy, wz = settings["weights"]
                g_total = abs(gx)*wx + abs(gy)*wy + abs(gz)*wz
                a_val = b_val = min(max(int(g_total * scale), 0), 100)

                self.abg_signal.emit(
                    f"A={a_val}  B={b_val}  GX={gx:.2f}  GY={gy:.2f}  GZ={gz:.2f}"
                )
            else:
                a_val = self.left_slider.value()
                b_val = self.right_slider.value()
                self.abg_signal.emit(f"A={a_val}  B={b_val}")

            self.a_bar_signal.emit(a_val)
            self.b_bar_signal.emit(b_val)

            if self.serial_export.isChecked():
                self.send_serial_data(a_val, b_val)
        else:
            self.log_signal.emit("[Test] Ignored: Force Test Mode is not enabled")

    def send_serial_data(self, a_val, b_val):
        try:
            port = self.com_port.currentText()
            baud = int(self.baud_rate.currentText())
            ser = serial.Serial(port, baud, timeout=1)
            message = f"A={a_val} B={b_val}\r\n"
            if self.delay_chars.isChecked():
                for char in message:
                    ser.write(char.encode())
                    ser.flush()
                    time.sleep(0.01)
            else:
                ser.write(message.encode())
                ser.flush()
            ser.close()
            self.log_signal.emit(f"[Serial] Sent: {message.strip()}")
        except Exception as e:
            self.log_signal.emit(f"[Serial Error] {e}")

    def start_udp_listener(self):
        def listen():
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind(("127.0.0.1", 6000))
            while True:
                data, _ = sock.recvfrom(1024)
                try:
                    decoded = data.decode().strip()
                    self.log_signal.emit(f"[UDP] Received: {decoded}")
                    self.last_udp_time = time.time()   # refresh watchdog heartbeat
                    if "|GF:" in decoded:
                        gf_part = decoded.split("|GF:")[1]
                        gx, gy, gz = map(float, gf_part.split(","))
                        profile = self.profile_selector.currentText()
                        settings = self.profiles.get(profile, self.profiles["F-16"])
                        scale = settings["scale"]
                        wx, wy, wz = settings["weights"]
                        g_total = abs(gx)*wx + abs(gy)*wy + abs(gz)*wz
                        a_val = b_val = min(max(int(g_total * scale), 0), 100)
                        self.last_udp_a = a_val
                        self.last_udp_b = b_val
                        if not self.test_mode.isChecked():
                            self.a_bar_signal.emit(a_val)
                            self.b_bar_signal.emit(b_val)
                            self.abg_signal.emit(
                                f"A={a_val}  B={b_val}  GX={gx:.2f}  GY={gy:.2f}  GZ={gz:.2f}"
                            )
                            if self.serial_export.isChecked():
                                self.send_serial_data(a_val, b_val)
                except Exception as e:
                    self.log_signal.emit(f"[UDP Error] {e}")
        threading.Thread(target=listen, daemon=True).start()

    def start_watchdog(self):
        def watchdog():
            while True:
                if time.time() - self.last_udp_time > 5:
                    self.log_signal.emit("[Watchdog] No UDP data received in 5s")
                    self.a_bar_signal.emit(0)
                    self.b_bar_signal.emit(0)
                    self.status_label.setStyleSheet("color: red;")
                    self.status_label.setText("Status: UDP Timeout — No data in 5s")
                    if self.serial_export.isChecked():
                        self.send_serial_data(0, 0)
                else:
                # Healthy state: reset to green
                    self.status_label.setStyleSheet("color: green;")
                    self.status_label.setText("Status: UDP Active")
                time.sleep(1)

        threading.Thread(target=watchdog, daemon=True).start()



    @pyqtSlot(str)
    def prepend_log(self, message):
        current = self.log_window.toPlainText()
        self.log_window.setPlainText(f"{message}\n{current}")
        cursor = self.log_window.textCursor()
        cursor.movePosition(cursor.Start)
        self.log_window.setTextCursor(cursor)

    @pyqtSlot(str)
    def update_abg_label(self, text):
        self.abg_label.setText(text)

    @pyqtSlot(int)
    def a_bar_update(self, value):
        self.a_bar.setValue(value)

    @pyqtSlot(int)
    def b_bar_update(self, value):
        self.b_bar.setValue(value)


class ProfileEditor(QDialog):
    def __init__(self, profiles):
        super().__init__()
        self.setWindowTitle("Profile Editor")
        self.resize(300, 400)
        self.profiles = profiles.copy()

        layout = QVBoxLayout()
        self.list_widget = QListWidget()
        self.list_widget.addItems(self.profiles.keys())
        layout.addWidget(self.list_widget)

        form = QFormLayout()
        self.name_input = QLineEdit()
        self.scale_input = QLineEdit()
        self.gx_input = QLineEdit()
        self.gy_input = QLineEdit()
        self.gz_input = QLineEdit()
        form.addRow("Name:", self.name_input)
        form.addRow("Scale:", self.scale_input)
        form.addRow("GX Weight:", self.gx_input)
        form.addRow("GY Weight:", self.gy_input)
        form.addRow("GZ Weight:", self.gz_input)
        layout.addLayout(form)

        btn_layout = QHBoxLayout()
        add_btn = QPushButton("Add")
        update_btn = QPushButton("Update")
        delete_btn = QPushButton("Delete")
        save_btn = QPushButton("Save")
        btn_layout.addWidget(add_btn)
        btn_layout.addWidget(update_btn)
        btn_layout.addWidget(delete_btn)
        btn_layout.addWidget(save_btn)
        layout.addLayout(btn_layout)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.setLayout(layout)

        add_btn.clicked.connect(self.add_profile)
        update_btn.clicked.connect(self.update_profile)
        delete_btn.clicked.connect(self.delete_profile)
        save_btn.clicked.connect(self.save_current_profile)
        self.list_widget.itemClicked.connect(self.load_selected_profile)

    def load_selected_profile(self, item):
        name = item.text()
        profile = self.profiles.get(name, {})
        self.name_input.setText(name)
        self.scale_input.setText(str(profile.get("scale", "")))
        weights = profile.get("weights", [0, 0, 0])
        self.gx_input.setText(str(weights[0]))
        self.gy_input.setText(str(weights[1]))
        self.gz_input.setText(str(weights[2]))

    def add_profile(self):
        name = self.name_input.text().strip()
        if not name:
            QMessageBox.warning(self, "Invalid", "Profile name cannot be empty.")
            return
        if name in self.profiles:
            QMessageBox.warning(self, "Invalid", f"Profile '{name}' already exists.")
            return
        try:
            scale = int(self.scale_input.text())
            gx = float(self.gx_input.text())
            gy = float(self.gy_input.text())
            gz = float(self.gz_input.text())
            self.profiles[name] = {"scale": scale, "weights": [gx, gy, gz]}
            self.list_widget.addItem(name)
        except ValueError:
            QMessageBox.warning(self, "Invalid", "Scale must be integer, weights must be numbers.")

    def update_profile(self):
        name = self.name_input.text().strip()
        if name not in self.profiles:
            QMessageBox.warning(self, "Invalid", "Profile not found.")
            return
        try:
            scale = int(self.scale_input.text())
            gx = float(self.gx_input.text())
            gy = float(self.gy_input.text())
            gz = float(self.gz_input.text())
            self.profiles[name] = {"scale": scale, "weights": [gx, gy, gz]}
        except ValueError:
            QMessageBox.warning(self, "Invalid", "Scale must be integer, weights must be numbers.")

    def delete_profile(self):
        name = self.name_input.text().strip()
        if name in self.profiles:
            del self.profiles[name]
            items = self.list_widget.findItems(name, Qt.MatchExactly)
            for item in items:
                self.list_widget.takeItem(self.list_widget.row(item))
            self.name_input.clear()
            self.scale_input.clear()
            self.gx_input.clear()
            self.gy_input.clear()
            self.gz_input.clear()

    def save_current_profile(self):
        name = self.name_input.text().strip()
        if not name:
            QMessageBox.warning(self, "Invalid", "Profile name cannot be empty.")
            return
        try:
            scale = int(self.scale_input.text())
            gx = float(self.gx_input.text())
            gy = float(self.gy_input.text())
            gz = float(self.gz_input.text())
            self.profiles[name] = {"scale": scale, "weights": [gx, gy, gz]}
            if not self.list_widget.findItems(name, Qt.MatchExactly):
                self.list_widget.addItem(name)
        except ValueError:
            QMessageBox.warning(self, "Invalid", "Scale must be integer, weights must be numbers.")

    def get_profiles(self):
        return self.profiles


if __name__ == "__main__":
    try:
        app = QApplication(sys.argv)
        gui = TensionerGUI()
        gui.show()
        sys.exit(app.exec_())
    except Exception as e:
        print(f"[Fatal Error] {e}")
