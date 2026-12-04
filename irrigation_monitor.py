#!/usr/bin/env python3
"""
Smart Irrigation, Advisory & Two-Way Runoff Dashboard
Uses Tkinter + PySerial + PyAutoGUI.

Parses 2-second telemetry from smart_irrigation_controller.ino:
  TELEM|TEMP:28.5|HUM:62.0|SOIL:DRY|LDR:SHADE|IN1:OFF|IN2:OFF|SERVO:90|MODE:AUTO
"""

from __future__ import annotations

from datetime import datetime
import json
import os
import queue
import re
import threading
import time
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk
import urllib.error
import urllib.request

import serial
import serial.tools.list_ports

try:
    import pyautogui  # type: ignore
except Exception:
    pyautogui = None

DEFAULT_BAUD = 115200
HIGH_TEMP_THRESHOLD_C = 32.0
DEFAULT_AI_URL = "https://ai.hackclub.com/proxy/v1/chat/completions"
DEFAULT_AI_MODEL = "openai/gpt-4o-mini"


def load_dotenv(path: str = ".env") -> dict[str, str]:
    """Load key=value pairs from a .env file into os.environ (without overwriting)."""
    loaded: dict[str, str] = {}
    if not os.path.isfile(path):
        return loaded
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
            loaded[key] = val
    return loaded


def ask_hackclub_ai(state: dict[str, str], question: str = "") -> str:
    """Query Hack Club AI API with live Arduino sensor telemetry."""
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
    api_key = os.environ.get("HACKCLUB_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("HACKCLUB_API_KEY is empty in .env")

    api_url = os.environ.get("HACKCLUB_API_URL", DEFAULT_AI_URL).strip() or DEFAULT_AI_URL
    model = os.environ.get("HACKCLUB_MODEL", DEFAULT_AI_MODEL).strip() or DEFAULT_AI_MODEL

    prompt = (
        "You are a concise smart-irrigation assistant for a farmer. "
        "Given the live Arduino sensor readings below, give a clear 2-sentence "
        "recommendation on whether to irrigate, wait for shade, or divert runoff.\n\n"
        f"Soil (D3): {state.get('soil')} | "
        f"Temp (D2): {state.get('temp')} C | Humidity (D2): {state.get('hum')} % | "
        f"Sunlight (D7): {state.get('ldr')} | "
        f"Valve Angle (D6): {state.get('servo')} deg | "
        f"Relays IN1/IN2 (D4/D5): {state.get('in1')}/{state.get('in2')} | "
        f"Mode: {state.get('mode')}"
    )
    if question:
        prompt += f"\nFarmer question: {question}"

    payload = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        api_url,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"].strip()

TELEM_RE = re.compile(
    r"TELEM\|TEMP:([^|]+)\|HUM:([^|]+)\|SOIL:(DRY|WET)\|LDR:(BRIGHT|SHADE)\|"
    r"IN1:(ON|OFF)\|IN2:(ON|OFF)\|SERVO:(\d+)\|MODE:(AUTO|MANUAL)"
)


def parse_telemetry_line(line: str) -> dict[str, str] | None:
    """Parse a TELEM|... line into a dictionary of sensor & actuator states."""
    match = TELEM_RE.search(line)
    if not match:
        return None
    return {
        "temp": match.group(1),
        "hum": match.group(2),
        "soil": match.group(3),
        "ldr": match.group(4),
        "in1": match.group(5),
        "in2": match.group(6),
        "servo": match.group(7),
        "mode": match.group(8),
    }


def evaluate_irrigation_advisory(
    soil: str, ldr: str, temp_str: str
) -> tuple[str, str]:
    """
    Evaluate Farmer 'Irrigate' click:
      Returns (status_code, message)
      status_code in {'BLOCKED_WET', 'WARN_EVAP', 'START_DRIP'}
    """
    if soil == "WET":
        return (
            "BLOCKED_WET",
            "Water NOT needed — soil moisture is already sufficient.",
        )

    try:
        temp_val = float(temp_str)
    except ValueError:
        temp_val = 0.0

    if ldr == "BRIGHT" and temp_val >= HIGH_TEMP_THRESHOLD_C:
        return (
            "WARN_EVAP",
            "Water needed, but high evaporation right now — scheduled for evening (or click Force Override).",
        )

    return (
        "START_DRIP",
        "Water NEEDED — starting root drip (Servo D6 -> 0 deg, Relay IN1 D4 -> ON).",
    )


class SmartIrrigationDashboard:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Smart Irrigation & Two-Way Runoff Controller")
        self.root.geometry("900x660")
        self.root.minsize(780, 560)

        self.serial_conn: serial.Serial | None = None
        self.stop_event = threading.Event()
        self.demo_running = False
        self.msg_queue: queue.Queue[tuple[str, str]] = queue.Queue()

        # Latest state
        self.has_telemetry = False
        self.latest_state: dict[str, str] = {
            "temp": "--",
            "hum": "--",
            "soil": "--",
            "ldr": "--",
            "in1": "OFF",
            "in2": "OFF",
            "servo": "90",
            "mode": "MANUAL",
        }

        # UI variables
        self.port_var = tk.StringVar()
        self.baud_var = tk.StringVar(value=str(DEFAULT_BAUD))
        self.status_var = tk.StringVar(value="Disconnected")
        self.mode_var = tk.StringVar(value="MANUAL")
        self.use_pyautogui_var = tk.BooleanVar(value=True)

        self.soil_var = tk.StringVar(value="--")
        self.dht_var = tk.StringVar(value="-- °C | -- %")
        self.ldr_var = tk.StringVar(value="--")
        self.servo_var = tk.StringVar(value="90° (Locked)")
        self.pumps_var = tk.StringVar(value="IN1: OFF | IN2: OFF")
        self.advisory_var = tk.StringVar(
            value="Connect Arduino or start Demo Mode to monitor sensors."
        )

        self._build_ui()
        self.refresh_ports()
        self.root.after(100, self._poll_queue)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        # 1. Connection Bar
        conn = ttk.LabelFrame(self.root, text="Serial Connection", padding=8)
        conn.pack(fill=tk.X, padx=12, pady=(10, 4))

        ttk.Label(conn, text="Port:").pack(side=tk.LEFT, padx=(0, 4))
        self.port_combo = ttk.Combobox(
            conn, textvariable=self.port_var, width=18, state="readonly"
        )
        self.port_combo.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(conn, text="Refresh", command=self.refresh_ports).pack(
            side=tk.LEFT, padx=(0, 8)
        )

        ttk.Label(conn, text="Baud:").pack(side=tk.LEFT, padx=(0, 4))
        ttk.Combobox(
            conn,
            textvariable=self.baud_var,
            values=["9600", "57600", "115200"],
            width=8,
            state="readonly",
        ).pack(side=tk.LEFT, padx=(0, 8))

        self.connect_btn = ttk.Button(
            conn, text="Connect", command=self.toggle_connection
        )
        self.connect_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.demo_btn = ttk.Button(
            conn, text="Demo Mode", command=self.toggle_demo
        )
        self.demo_btn.pack(side=tk.LEFT, padx=(0, 8))

        ttk.Checkbutton(
            conn,
            text="PyAutoGUI Alerts",
            variable=self.use_pyautogui_var,
        ).pack(side=tk.LEFT, padx=(4, 8))

        ttk.Label(conn, textvariable=self.status_var).pack(side=tk.RIGHT)

        # 2. Live Sensor Cards
        cards = ttk.Frame(self.root, padding=(12, 4))
        cards.pack(fill=tk.X)
        for col in range(5):
            cards.columnconfigure(col, weight=1, uniform="cards")

        self.soil_lbl = self._make_card(cards, 0, "Soil Status (D3)", self.soil_var)
        self._make_card(cards, 1, "Temp & Hum (D2)", self.dht_var)
        self.ldr_lbl = self._make_card(cards, 2, "Sunlight (D7 LDR)", self.ldr_var)
        self._make_card(cards, 3, "Valve Angle (D6)", self.servo_var)
        self._make_card(cards, 4, "Pumps (D4, D5)", self.pumps_var)

        # 3. Farmer Control Bar
        ctrl = ttk.LabelFrame(self.root, text="Farmer Control & Mode", padding=10)
        ctrl.pack(fill=tk.X, padx=12, pady=4)

        ttk.Button(
            ctrl, text="Irrigate (Smart Check)", command=self.on_irrigate_click
        ).pack(side=tk.LEFT, padx=(0, 8))

        ttk.Button(
            ctrl, text="Force Override", command=self.on_force_override
        ).pack(side=tk.LEFT, padx=(0, 8))

        ttk.Button(
            ctrl, text="Divert Runoff (180° + D5)", command=self.on_drain_click
        ).pack(side=tk.LEFT, padx=(0, 8))

        ttk.Button(
            ctrl, text="Stop / Lock (90°)", command=self.on_stop_click
        ).pack(side=tk.LEFT, padx=(0, 8))

        ttk.Button(
            ctrl, text="Test Servo (0°/90°/180°)", command=self.cycle_servo_test
        ).pack(side=tk.LEFT, padx=(0, 8))

        ttk.Button(
            ctrl, text="Snapshot (PyAutoGUI)", command=self.take_snapshot
        ).pack(side=tk.LEFT, padx=(0, 8))

        self.ai_btn = ttk.Button(
            ctrl, text="Ask AI Advisor", command=self.on_ask_ai_click
        )
        self.ai_btn.pack(side=tk.LEFT, padx=(0, 12))

        ttk.Label(ctrl, text="Mode:").pack(side=tk.LEFT, padx=(8, 4))
        self.mode_btn = ttk.Button(
            ctrl, text="MANUAL (Switch to AUTO)", command=self.toggle_mode
        )
        self.mode_btn.pack(side=tk.LEFT)

        # Advisory banner
        adv_frame = ttk.Frame(self.root, padding=(12, 2))
        adv_frame.pack(fill=tk.X)
        self.adv_label = tk.Label(
            adv_frame,
            textvariable=self.advisory_var,
            font=("Sans", 10, "bold"),
            fg="#1e3a8a",
            anchor="w",
        )
        self.adv_label.pack(fill=tk.X)

        # 4. Recent Events Log
        log_frame = ttk.LabelFrame(self.root, text="Recent Events Log", padding=8)
        log_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=(4, 10))

        self.log_text = scrolledtext.ScrolledText(
            log_frame, height=14, state=tk.DISABLED, font=("Monospace", 10)
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)

        btn_row = ttk.Frame(log_frame)
        btn_row.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(btn_row, text="Clear Log", command=self.clear_log).pack(
            side=tk.RIGHT
        )

    def _make_card(
        self, parent: ttk.Frame, col: int, title: str, var: tk.StringVar
    ) -> tk.Label:
        frame = ttk.LabelFrame(parent, text=title, padding=8)
        frame.grid(row=0, column=col, sticky="nsew", padx=3)
        lbl = tk.Label(
            frame,
            textvariable=var,
            font=("Sans", 12, "bold"),
            anchor="center",
            pady=8,
            wraplength=150,
        )
        lbl.pack(fill=tk.BOTH, expand=True)
        return lbl

    def refresh_ports(self) -> None:
        ports = [p.device for p in serial.tools.list_ports.comports()]
        self.port_combo["values"] = ports
        if ports and self.port_var.get() not in ports:
            self.port_var.set(ports[0])
        elif not ports:
            self.port_var.set("")

    def toggle_connection(self) -> None:
        if self.serial_conn is not None:
            self.disconnect()
        else:
            self.connect()

    def connect(self) -> None:
        if self.demo_running:
            self.toggle_demo()

        port = self.port_var.get().strip()
        if not port:
            self.status_var.set("No serial port selected")
            return

        baud = int(self.baud_var.get())
        try:
            self.serial_conn = serial.Serial(port, baudrate=baud, timeout=0.5)
        except serial.SerialException as exc:
            self.status_var.set(f"Error: {str(exc)[:35]}")
            self._log_event(f"Serial error on {port}: {exc}")
            self.serial_conn = None
            return

        self.stop_event.clear()
        self.has_telemetry = False
        threading.Thread(target=self._read_serial_loop, daemon=True).start()
        self.connect_btn.config(text="Disconnect")
        self.status_var.set(f"Connected: {port}")
        self._log_event(f"Connected to {port} at {baud} baud")

    def disconnect(self) -> None:
        self.stop_event.set()
        if self.serial_conn is not None:
            try:
                self.serial_conn.close()
            except serial.SerialException:
                pass
            self.serial_conn = None
        self.connect_btn.config(text="Connect")
        self.status_var.set("Disconnected")

    def _send_command(self, cmd: str) -> None:
        if self.serial_conn is not None and self.serial_conn.is_open:
            try:
                self.serial_conn.write((cmd + "\n").encode("utf-8"))
            except serial.SerialException as exc:
                self._log_event(f"Failed to send '{cmd}': {exc}")

    def _read_serial_loop(self) -> None:
        while not self.stop_event.is_set() and self.serial_conn is not None:
            try:
                raw = self.serial_conn.readline()
            except serial.SerialException as exc:
                self.msg_queue.put(("error", str(exc)))
                break
            if not raw:
                continue
            line = raw.decode("utf-8", errors="replace").strip()
            if line:
                self.msg_queue.put(("line", line))

    # ------------------------------------------------------------------
    # Farmer Controls
    # ------------------------------------------------------------------
    def on_irrigate_click(self) -> None:
        if not self.has_telemetry:
            msg = "Waiting for live sensor data — connect Arduino (or start Demo Mode) first."
            self.advisory_var.set(msg)
            self.adv_label.config(fg="#b45309")
            self._log_event(msg)
            if self.use_pyautogui_var.get():
                if pyautogui is not None:
                    pyautogui.alert(text=msg, title="No Sensor Data")
                else:
                    messagebox.showwarning("No Sensor Data", msg)
            return

        code, msg = evaluate_irrigation_advisory(
            self.latest_state["soil"],
            self.latest_state["ldr"],
            self.latest_state["temp"],
        )
        dht_info = (
            f"\n\nDHT22 Reading: {self.latest_state['temp']} °C | "
            f"{self.latest_state['hum']} % Humidity\n"
            f"Soil (D3): {self.latest_state['soil']} | Sunlight (D7): {self.latest_state['ldr']}"
        )
        self.advisory_var.set(msg)

        if code == "BLOCKED_WET":
            self._log_event("Farmer clicked Irrigate -> Blocked: Soil already wet.")
            self.adv_label.config(fg="#15803d")
            if self.use_pyautogui_var.get():
                if pyautogui is not None:
                    pyautogui.alert(text=msg + dht_info, title="Irrigation Blocked")
                else:
                    messagebox.showinfo("Irrigation Blocked", msg + dht_info)
        elif code == "WARN_EVAP":
            self._log_event(
                "Farmer clicked Irrigate -> Warning: High evaporation (bright sun + heat)."
            )
            self.adv_label.config(fg="#b45309")
            if self.use_pyautogui_var.get():
                if pyautogui is not None:
                    choice = pyautogui.confirm(
                        text=msg + dht_info,
                        title="High Evaporation Warning",
                        buttons=["Schedule Evening", "Force Override"],
                    )
                    override = choice == "Force Override"
                else:
                    override = messagebox.askyesno(
                        "High Evaporation Warning",
                        msg + dht_info + "\n\nClick Yes to Force Override.",
                    )
                if override:
                    self.on_force_override()
        else:
            self._log_event("Farmer clicked Irrigate -> Water NEEDED, starting root drip (IN1 & IN2 ON).")
            self.adv_label.config(fg="#1d4ed8")
            self._send_command("IRRIGATE")
            if self.demo_running:
                self.latest_state.update({"in1": "ON", "in2": "ON", "servo": "0"})
                self._apply_state(self.latest_state)
            if self.use_pyautogui_var.get():
                if pyautogui is not None:
                    pyautogui.alert(text=msg + dht_info, title="Irrigation Started")
                else:
                    messagebox.showinfo("Irrigation Started", msg + dht_info)

    def on_force_override(self) -> None:
        msg = "Force Override -> Servo D6 set to 0°, Relays IN1 (D4) & IN2 (D5) ON."
        self.advisory_var.set(msg)
        self.adv_label.config(fg="#1d4ed8")
        self._log_event(msg)
        self._send_command("FORCE_IRRIGATE")
        if self.demo_running:
            self.latest_state.update({"in1": "ON", "in2": "ON", "servo": "0"})
            self._apply_state(self.latest_state)

    def on_drain_click(self) -> None:
        msg = "Excess water diverted back to storage tank (Servo 180°, Relay IN2 D5 ON)."
        self.advisory_var.set(msg)
        self.adv_label.config(fg="#7c3aed")
        self._log_event(msg)
        self._send_command("DRAIN")
        if self.demo_running:
            self.latest_state.update({"in1": "OFF", "in2": "ON", "servo": "180"})
            self._apply_state(self.latest_state)

    def on_stop_click(self) -> None:
        msg = "All pumps stopped — Diverter Valve locked at 90°."
        self.advisory_var.set(msg)
        self.adv_label.config(fg="#374151")
        self._log_event(msg)
        self._send_command("STOP")
        if self.demo_running:
            self.latest_state.update({"in1": "OFF", "in2": "OFF", "servo": "90"})
            self._apply_state(self.latest_state)

    def cycle_servo_test(self) -> None:
        cur = self.latest_state.get("servo", "90")
        next_angle = {"90": "0", "0": "180", "180": "90"}.get(cur, "0")
        self._send_command(f"SERVO:{next_angle}")
        self.latest_state["servo"] = next_angle
        self._apply_state(self.latest_state)
        self._log_event(f"Servo test -> {next_angle}°")

    def toggle_mode(self) -> None:
        new_mode = "MANUAL" if self.mode_var.get() == "AUTO" else "AUTO"
        self.mode_var.set(new_mode)
        self.latest_state["mode"] = new_mode
        if new_mode == "AUTO":
            self.mode_btn.config(text="AUTO (Switch to MANUAL)")
            self._send_command("MODE:AUTO")
            self._log_event("Switched to AUTO mode.")
        else:
            self.mode_btn.config(text="MANUAL (Switch to AUTO)")
            self._send_command("MODE:MANUAL")
            self._log_event("Switched to ADVISORY / MANUAL mode.")

    def take_snapshot(self) -> None:
        if pyautogui is None:
            self._log_event("PyAutoGUI unavailable in current display environment.")
            return
        os.makedirs("snapshots", exist_ok=True)
        fname = datetime.now().strftime("snapshots/irrigation_%Y%m%d_%H%M%S.png")
        pyautogui.screenshot(fname)
        self._log_event(f"PyAutoGUI screenshot saved: {fname}")

    def on_ask_ai_click(self) -> None:
        self.ai_btn.config(state=tk.DISABLED)
        self.advisory_var.set("Asking Hack Club AI Advisor...")
        self._log_event("Querying Hack Club AI Advisor with live sensor data...")
        snapshot = dict(self.latest_state)

        def _worker() -> None:
            try:
                reply = ask_hackclub_ai(snapshot)
                self.msg_queue.put(("ai_ok", reply))
            except Exception as exc:
                self.msg_queue.put(("ai_err", str(exc)))

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Demo Mode
    # ------------------------------------------------------------------
    def toggle_demo(self) -> None:
        if self.demo_running:
            self.demo_running = False
            self.stop_event.set()
            self.demo_btn.config(text="Demo Mode")
            self.status_var.set("Disconnected")
            return

        if self.serial_conn is not None:
            self.disconnect()

        self.demo_running = True
        self.stop_event.clear()
        self.demo_btn.config(text="Stop Demo")
        self.status_var.set("Demo Mode (Simulated)")
        threading.Thread(target=self._demo_loop, daemon=True).start()

    def _demo_loop(self) -> None:
        scenarios = [
            # Case C: Dry + Shade -> Auto/Irrigate starts
            ("27.4", "64.0", "DRY", "SHADE", "ON", "OFF", "0"),
            # Case A: Wet + Shade -> Blocked / Locked
            ("26.8", "72.0", "WET", "SHADE", "OFF", "OFF", "90"),
            # Case B: Dry + Bright Sun + High Temp -> Evap warning
            ("35.2", "38.0", "DRY", "BRIGHT", "OFF", "OFF", "90"),
        ]
        idx = 0
        while self.demo_running and not self.stop_event.is_set():
            temp, hum, soil, ldr, in1, in2, servo = scenarios[(idx // 3) % len(scenarios)]
            mode = self.mode_var.get()
            if mode == "MANUAL":
                in1 = self.latest_state["in1"]
                in2 = self.latest_state["in2"]
                servo = self.latest_state["servo"]
            line = (
                f"TELEM|TEMP:{temp}|HUM:{hum}|SOIL:{soil}|LDR:{ldr}|"
                f"IN1:{in1}|IN2:{in2}|SERVO:{servo}|MODE:{mode}"
            )
            self.msg_queue.put(("line", line))
            idx += 1
            time.sleep(2.0)

    # ------------------------------------------------------------------
    # Queue & UI updates
    # ------------------------------------------------------------------
    def _poll_queue(self) -> None:
        while not self.msg_queue.empty():
            kind, payload = self.msg_queue.get_nowait()
            if kind == "error":
                self._log_event(f"Serial disconnected: {payload}")
                self.disconnect()
            elif kind == "ai_ok":
                self.ai_btn.config(state=tk.NORMAL)
                self.advisory_var.set(f"AI Advisor: {payload}")
                self.adv_label.config(fg="#0f766e")
                self._log_event(f"AI Advisor -> {payload}")
                if self.use_pyautogui_var.get():
                    if pyautogui is not None:
                        pyautogui.alert(text=payload, title="AI Irrigation Advisor")
                    else:
                        messagebox.showinfo("AI Irrigation Advisor", payload)
            elif kind == "ai_err":
                self.ai_btn.config(state=tk.NORMAL)
                self.advisory_var.set(f"AI Error: {payload}")
                self.adv_label.config(fg="#b91c1c")
                self._log_event(f"AI Error -> {payload}")
                if self.use_pyautogui_var.get():
                    if pyautogui is not None:
                        pyautogui.alert(text=payload, title="AI Advisor Error")
                    else:
                        messagebox.showerror("AI Advisor Error", payload)
            elif kind == "line":
                if payload.startswith("EVENT:"):
                    self._log_event(payload[6:])
                else:
                    parsed = parse_telemetry_line(payload)
                    if parsed:
                        self._apply_state(parsed)
                    else:
                        self._log_event(payload)
        self.root.after(100, self._poll_queue)

    def _apply_state(self, state: dict[str, str]) -> None:
        self.has_telemetry = True
        self.latest_state.update(state)

        soil = state["soil"]
        self.soil_var.set(soil)
        self.soil_lbl.config(fg="#b91c1c" if soil == "DRY" else "#15803d")

        self.dht_var.set(f"{state['temp']} °C | {state['hum']} %")

        ldr = state["ldr"]
        self.ldr_var.set("BRIGHT SUN" if ldr == "BRIGHT" else "SHADE / EVENING")
        self.ldr_lbl.config(fg="#d97706" if ldr == "BRIGHT" else "#0f766e")

        angle = state["servo"]
        angle_desc = {
            "0": "0° (Supply Open)",
            "90": "90° (Locked)",
            "180": "180° (Drain Open)",
        }.get(angle, f"{angle}°")
        self.servo_var.set(angle_desc)

        self.pumps_var.set(f"IN1: {state['in1']} | IN2: {state['in2']}")

        mode = state["mode"]
        self.mode_var.set(mode)
        self.mode_btn.config(
            text="AUTO (Switch to MANUAL)" if mode == "AUTO" else "MANUAL (Switch to AUTO)"
        )

    def _log_event(self, text: str) -> None:
        ts = datetime.now().strftime("%I:%M %p")
        self.log_text.config(state=tk.NORMAL)
        self.log_text.insert(tk.END, f"{ts} — {text}\n")
        self.log_text.see(tk.END)
        self.log_text.config(state=tk.DISABLED)

    def clear_log(self) -> None:
        self.log_text.config(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.config(state=tk.DISABLED)

    def _on_close(self) -> None:
        self.demo_running = False
        self.disconnect()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    SmartIrrigationDashboard(root)
    root.mainloop()


if __name__ == "__main__":
    main()
