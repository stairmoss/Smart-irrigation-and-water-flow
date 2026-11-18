# Arduino-Based Smart Irrigation and Water Flow Controller

## Pinout

| Component | Arduino Pin | Notes |
| --- | --- | --- |
| Water Flow Sensor (Signal) | `D2` | Hardware interrupt (`INT0`), `INPUT_PULLUP` |
| Soil Moisture Sensor (DO) | `D3` | Digital input (`HIGH` = Dry by default) |
| Relay Channel 1 (IN1) | `D8` | Active-LOW by default |
| Relay Channel 2 (IN2) | `D9` | Active-LOW by default |

## Compile & Upload with `arduino-cli`

1. **Compile** for Arduino Uno:
   ```bash
   arduino-cli compile --fqbn arduino:avr:uno smart_irrigation_controller
   ```
   *(For Arduino Nano, use `--fqbn arduino:avr:nano` or `--fqbn arduino:avr:nano:cpu=atmega328old`.)*

2. **Check connected board port**:
   ```bash
   arduino-cli board list
   ```

3. **Upload** (replace `/dev/ttyUSB0` or `/dev/ttyACM0` with your detected port):
   ```bash
   arduino-cli upload -p /dev/ttyACM0 --fqbn arduino:avr:uno smart_irrigation_controller
   ```

4. **Monitor Serial output** (`115200` baud) — choose one of:
   - **Arduino IDE / `arduino-cli` Serial Monitor**:
     ```bash
     arduino-cli monitor -p /dev/ttyACM0 -c baudrate=115200
     ```
   - **Python Live GUI Dashboard (`Tkinter` + `PySerial`)**:
     ```bash
     python3 irrigation_monitor.py
     ```
     > **Note:** Only one application can open a serial port at a time. Close the Arduino IDE Serial Monitor before clicking **Connect** in `irrigation_monitor.py` (the GUI also includes a built-in Serial Monitor log and a **Demo Mode** button for offline testing).
