# Smart Irrigation and Water Flow Controller

An Arduino-based automated irrigation controller that monitors soil moisture and water flow in real time, drives a 2-channel relay module, and streams live telemetry to both the Arduino Serial Monitor and a Python (`Tkinter` + `PySerial`) desktop dashboard.

## Features

- **Automated Soil-Based Irrigation (`D3`)**: Immediately turns both relay channels ON when soil is dry (`LOW` / no signal) and turns them OFF when soil is wet (`HIGH` / signal present).
- **2-Channel Relay Control (`D8`, `D9`)**: Drives both relay channels together with configurable active-HIGH / active-LOW logic (`RELAY_ACTIVE_LOW = false` by default).
- **Continuous Water Flow Sensing (`D2`)**: Uses hardware external interrupt (`INT0`) to count flow pulses and compute real-time flow rate (`L/min`) and cumulative volume (`L`) every second.
- **Live Python GUI Dashboard (`irrigation_monitor.py`)**: Displays Soil Moisture, Relay State, Water Flow Rate, and Total Volume cards alongside a live Serial Monitor log and an offline **Demo Mode**.

## Hardware Pinout

| Component | Arduino Pin | Mode / Configuration | Notes |
| --- | --- | --- | --- |
| Water Flow Sensor (Signal) | `D2` | `INPUT_PULLUP` (`INT0`) | Rising-edge pulse interrupt |
| Soil Moisture Sensor (DO) | `D3` | `INPUT` | `LOW` = Dry (ON), `HIGH` = Wet (OFF) |
| Relay Channel 1 (IN1) | `D8` | `OUTPUT` | Active-HIGH (`HIGH` = ON, `LOW` = OFF) |
| Relay Channel 2 (IN2) | `D9` | `OUTPUT` | Active-HIGH (`HIGH` = ON, `LOW` = OFF) |

## Configuration

Adjustable constants in [`smart_irrigation_controller.ino`](smart_irrigation_controller/smart_irrigation_controller.ino):

- `RELAY_ACTIVE_LOW`: `false` for active-HIGH relay modules (`true` for active-LOW).
- `SOIL_DRY_STATE`: `LOW` when dry (`HIGH` if your sensor outputs `HIGH` when dry).
- `FLOW_CALIBRATION_FACTOR`: `7.5f` for YF-S201 (`Hz = 7.5 * L/min`).

## Getting Started

### 1. Compile & Upload with `arduino-cli`

```bash
# Compile for Arduino Uno (use arduino:avr:nano for Nano)
arduino-cli compile --fqbn arduino:avr:uno smart_irrigation_controller

# Check connected serial port
arduino-cli board list

# Upload to the detected port (e.g., /dev/ttyUSB0 or /dev/ttyACM0)
arduino-cli upload -p /dev/ttyUSB0 --fqbn arduino:avr:uno smart_irrigation_controller
```

### 2. Monitor Live Telemetry

Choose **one** serial viewer at a time (only one application can hold a serial port open):

- **Python Live GUI Dashboard** (`Tkinter` + `PySerial`):
  ```bash
  python3 irrigation_monitor.py
  ```
  Select your port (e.g., `/dev/ttyUSB0`), set baud to `115200`, and click **Connect** (or click **Demo Mode** to preview without hardware).

- **Arduino CLI / IDE Serial Monitor** (`115200` baud):
  ```bash
  arduino-cli monitor -p /dev/ttyUSB0 -c baudrate=115200
  ```

## Project Structure

```text
.
├── smart_irrigation_controller/
│   └── smart_irrigation_controller.ino   # Arduino firmware
├── irrigation_monitor.py                 # Tkinter + PySerial live dashboard
├── README.md                             # Project documentation
└── .gitignore
```
