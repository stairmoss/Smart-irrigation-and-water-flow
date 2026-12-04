# Smart Irrigation, Advisory & Two-Way Runoff Controller

An Arduino-based smart irrigation system with DHT22 temperature/humidity evaporation risk tracking, digital soil moisture sensing, LDR sunlight detection, a 2-channel relay pump controller, an SG90 3-way diverter servo valve, and a Python (`Tkinter` + `PySerial` + `PyAutoGUI`) farmer dashboard.

## Exact Pin Mapping (`D2` – `D7`)

| Component | Arduino Pin | Function |
| --- | --- | --- |
| DHT22 Temp & Humidity Sensor (`DATA`) | `D2` | Air temperature & humidity for evaporation risk |
| Soil Moisture Sensor (`DO`) | `D3` | Digital dry (`HIGH`) vs. wet (`LOW`) threshold |
| Relay `IN1` | `D4` | Main Supply Pump / Valve (waters roots) |
| Relay `IN2` | `D5` | Drain / Runoff Recovery Pump (recycles excess water) |
| SG90 Micro Servo (`PWM`) | `D6` | 3-Way Diverter Gate (`0°` Supply, `90°` Locked, `180°` Drain) |
| KY-018 / LM393 LDR Sensor (`DO`) | `D7` | Bright midday sun (`LOW`) vs. shade/evening (`HIGH`) |

## System Workflow

- **2-Second Continuous Sensing**: Streams `D2` (Temp/Humidity), `D3` (Soil), `D7` (LDR), `D6` (Servo angle), and `D4`/`D5` (Relay states) to the dashboard.
- **Smart "Irrigate" Advisory Check**:
  - **Soil already wet (`D3 = WET`)**: Blocks watering and alerts `"Water NOT needed — soil moisture is already sufficient."`
  - **Soil dry + bright sun & high heat (`D7 = BRIGHT` & `Temp >= 32°C`)**: Warns of high evaporation and offers **Force Override** or evening scheduling.
  - **Soil dry + safe sun/temp**: Confirms `"Water NEEDED — starting root drip"`, sets Servo (`D6`) to `0°`, and turns Relay `IN1` (`D4`) ON.
- **AUTO Mode & Runoff Protection**: Waters automatically in `AUTO` mode under safe sun/heat until `D3` flips wet, and supports two-way runoff recovery (`D4` OFF, `D6 = 180°`, `D5` ON).

## Compile, Upload & Run Dashboard

```bash
# Install required Arduino library (one-time)
arduino-cli lib install "DHT sensor library"

# Compile & upload
arduino-cli compile --fqbn arduino:avr:uno smart_irrigation_controller
arduino-cli upload -p /dev/ttyUSB0 --fqbn arduino:avr:uno smart_irrigation_controller

# Launch Python Dashboard (Tkinter + PySerial + PyAutoGUI)
python3 irrigation_monitor.py
```
