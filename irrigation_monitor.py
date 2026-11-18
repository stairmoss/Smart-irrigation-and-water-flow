#!/usr/bin/env python3
"""
Live Tkinter + PySerial dashboard for the Arduino Smart Irrigation
and Water Flow Controller.

Parses telemetry lines emitted by smart_irrigation_controller.ino:
  Soil: DRY | Relays(8,9): ON  | Flow: 1.25 L/min | Total: 0.042 L
"""

from __future__ import annotations

import queue
import re
import threading
import time
import tkinter as tk
from tkinter import scrolledtext, ttk

import serial
import serial.tools.list_ports

TELEMETRY_RE = re.compile(
    r"Soil:\s*(DRY|WET)\s*\|\s*"
    r"Relays\(8,9\):\s*(ON|OFF)\s*\|\s*"
    r"Flow:\s*([\d.]+)\s*L/min\s*\|\s*"
    r"Total:\s*([\d.]+)\s*L"
)

DEFAULT_BAUD = 115200


def parse_telemetry_line(line: str) -> dict[str, str] | None:
    """Extract soil, relay, flow rate, and total volume from an Arduino line."""
    match = TELEMETRY_RE.search(line)
    if not match:
        return None
    return {
        "soil": match.group(1),
        "relays": match.group(2),
        "flow": match.group(3),
        "total": match.group(4),
    }


class IrrigationMonitorApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Smart Irrigation & Water Flow Monitor")
        self.root.geometry("760x560")
        self.root.minsize(640, 480)

        self.serial_conn: serial.Serial | None = None
        self.reader_thread: threading.Thread | None = None
        self.stop_event = threading.Event()
        self.demo_running = False
        self.msg_queue: queue.Queue[tuple[str, str]] = queue.Queue()

        self.port_var = tk.StringVar()
        self.baud_var = tk.StringVar(value=str(DEFAULT_BAUD))
        self.status_var = tk.StringVar(value="Disconnected")

        self.soil_var = tk.StringVar(value="--")
        self.relays_var = tk.StringVar(value="--")
        self.flow_var = tk.StringVar(value="0.00 L/min")
        self.total_var = tk.StringVar(value="0.000 L")

        self._build_ui()
        self.refresh_ports()
        self.root.after(100, self._poll_queue)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        # Top connection bar
        conn_frame = ttk.LabelFrame(self.root, text="Serial Connection", padding=10)
        conn_frame.pack(fill=tk.X, padx=12, pady=(10, 6))

        ttk.Label(conn_frame, text="Port:").pack(side=tk.LEFT, padx=(0, 4))
        self.port_combo = ttk.Combobox(
            conn_frame, textvariable=self.port_var, width=22, state="readonly"
        )
        self.port_combo.pack(side=tk.LEFT, padx=(0, 6))

        ttk.Button(conn_frame, text="Refresh", command=self.refresh_ports).pack(
            side=tk.LEFT, padx=(0, 10)
        )

        ttk.Label(conn_frame, text="Baud:").pack(side=tk.LEFT, padx=(0, 4))
        baud_combo = ttk.Combobox(
            conn_frame,
            textvariable=self.baud_var,
            values=["9600", "57600", "115200"],
            width=8,
            state="readonly",
        )
        baud_combo.pack(side=tk.LEFT, padx=(0, 10))

        self.connect_btn = ttk.Button(
            conn_frame, text="Connect", command=self.toggle_connection
        )
        self.connect_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.demo_btn = ttk.Button(
            conn_frame, text="Demo Mode", command=self.toggle_demo
        )
        self.demo_btn.pack(side=tk.LEFT, padx=(0, 10))

        ttk.Label(conn_frame, textvariable=self.status_var).pack(
            side=tk.RIGHT, padx=(6, 0)
        )

        # Sensor metric cards
        cards_frame = ttk.Frame(self.root, padding=(12, 6))
        cards_frame.pack(fill=tk.X)
        for col in range(4):
            cards_frame.columnconfigure(col, weight=1, uniform="cards")

        self.soil_label = self._make_card(cards_frame, 0, "Soil Moisture (D3)", self.soil_var)
        self.relays_label = self._make_card(cards_frame, 1, "Relays 1 & 2 (D8, D9)", self.relays_var)
        self.flow_label = self._make_card(cards_frame, 2, "Water Flow (D2)", self.flow_var)
        self.total_label = self._make_card(cards_frame, 3, "Total Volume", self.total_var)

        # Raw Serial Monitor log
        log_frame = ttk.LabelFrame(
            self.root, text="Live Serial Monitor Output", padding=10
        )
        log_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=(6, 12))

        self.log_text = scrolledtext.ScrolledText(
            log_frame, height=14, state=tk.DISABLED, font=("Monospace", 10)
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)

        btn_row = ttk.Frame(log_frame)
        btn_row.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(btn_row, text="Clear Log", command=self.clear_log).pack(side=tk.RIGHT)

    def _make_card(
        self, parent: ttk.Frame, col: int, title: str, var: tk.StringVar
    ) -> tk.Label:
        frame = ttk.LabelFrame(parent, text=title, padding=10)
        frame.grid(row=0, column=col, sticky="nsew", padx=4)
        lbl = tk.Label(
            frame,
            textvariable=var,
            font=("Sans", 15, "bold"),
            anchor="center",
            pady=10,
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
            msg = str(exc)
            if "busy" in msg.lower() or "permission" in msg.lower():
                self.status_var.set("Port busy (close Arduino IDE Serial Monitor)")
            else:
                self.status_var.set(f"Error: {msg[:40]}")
            self._append_log(f"[ERROR] Could not open {port}: {exc}")
            self.serial_conn = None
            return

        self.stop_event.clear()
        self.reader_thread = threading.Thread(target=self._read_serial_loop, daemon=True)
        self.reader_thread.start()
        self.connect_btn.config(text="Disconnect")
        self.status_var.set(f"Connected: {port} @ {baud}")
        self._append_log(f"[INFO] Connected to {port} at {baud} baud")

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
        self._append_log("[INFO] Disconnected")

    def _read_serial_loop(self) -> None:
        while not self.stop_event.is_set() and self.serial_conn is not None:
            try:
                raw = self.serial_conn.readline()
            except serial.SerialException as exc:
                self.msg_queue.put(("error", f"Serial read error: {exc}"))
                break

            if not raw:
                continue

            line = raw.decode("utf-8", errors="replace").strip()
            if line:
                self.msg_queue.put(("line", line))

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
        total = 0.0
        tick = 0
        while self.demo_running and not self.stop_event.is_set():
            dry = (tick % 10) < 5
            soil = "DRY" if dry else "WET"
            relays = "ON " if dry else "OFF"
            flow = 2.40 if dry else 0.00
            total += flow / 60.0
            line = (
                f"Soil: {soil} | Relays(8,9): {relays} | "
                f"Flow: {flow:.2f} L/min | Total: {total:.3f} L"
            )
            self.msg_queue.put(("line", line))
            tick += 1
            time.sleep(1.0)

    def _poll_queue(self) -> None:
        while not self.msg_queue.empty():
            kind, payload = self.msg_queue.get_nowait()
            if kind == "error":
                self._append_log(f"[ERROR] {payload}")
                self.disconnect()
            elif kind == "line":
                self._append_log(payload)
                parsed = parse_telemetry_line(payload)
                if parsed:
                    self._update_cards(parsed)
        self.root.after(100, self._poll_queue)

    def _update_cards(self, data: dict[str, str]) -> None:
        soil = data["soil"]
        relays = data["relays"]

        self.soil_var.set(soil)
        self.soil_label.config(
            fg="#b91c1c" if soil == "DRY" else "#15803d"
        )

        self.relays_var.set(relays)
        self.relays_label.config(
            fg="#1d4ed8" if relays == "ON" else "#4b5563"
        )

        self.flow_var.set(f"{data['flow']} L/min")
        self.total_var.set(f"{data['total']} L")

    def _append_log(self, text: str) -> None:
        self.log_text.config(state=tk.NORMAL)
        self.log_text.insert(tk.END, text + "\n")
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
    IrrigationMonitorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
