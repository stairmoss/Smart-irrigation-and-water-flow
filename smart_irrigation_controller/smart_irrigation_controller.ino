/*
 * Arduino-Based Smart Irrigation and Water Flow Controller
 *
 * Hardware Connections:
 *   - Soil Moisture Sensor (Digital Out) -> D3
 *   - Water Flow Sensor (Pulse Out)      -> D2 (External Interrupt INT0)
 *   - 2-Channel Relay Module:
 *       Relay 1 (IN1)                    -> D8
 *       Relay 2 (IN2)                    -> D9
 *
 * Behavior:
 *   - Reads digital soil moisture sensor on D3 (with debounce).
 *   - When soil is dry (water needed), turns ON both Relay 1 (D8) and Relay 2 (D9).
 *   - When soil is wet, turns OFF both relays.
 *   - Continuously measures water flow rate (L/min) and total volume (L) via D2 interrupt.
 *   - Prints live telemetry over Serial at 115200 baud.
 */

#include <Arduino.h>

// ============================================================================
// Pin Definitions
// ============================================================================
constexpr uint8_t PIN_FLOW_SENSOR   = 2;  // Interrupt pin (INT0 on Uno/Nano)
constexpr uint8_t PIN_SOIL_MOISTURE = 3;  // Digital soil moisture sensor
constexpr uint8_t PIN_RELAY_1       = 8;  // 2-channel relay IN1
constexpr uint8_t PIN_RELAY_2       = 9;  // 2-channel relay IN2

// ============================================================================
// Sensor & Relay Configuration
// ============================================================================
// Set to false for active-HIGH relay modules (HIGH = ON, LOW = OFF).
// Set to true for active-LOW relay modules (LOW = ON, HIGH = OFF).
constexpr bool RELAY_ACTIVE_LOW = false;
constexpr uint8_t RELAY_ON  = RELAY_ACTIVE_LOW ? LOW : HIGH;
constexpr uint8_t RELAY_OFF = RELAY_ACTIVE_LOW ? HIGH : LOW;

// Digital soil moisture module outputs LOW when soil is DRY, HIGH when WET.
// Change to HIGH if your sensor outputs HIGH when dry.
constexpr uint8_t SOIL_DRY_STATE = LOW;

// Calibration factor for YF-S201 Hall-effect flow sensor:
// Frequency (Hz) = 7.5 * Flow rate (L/min)  [some variants use 4.5]
constexpr float FLOW_CALIBRATION_FACTOR = 7.5f;

// Timing constant
constexpr unsigned long SAMPLE_INTERVAL_MS = 1000;  // 1-second flow/telemetry window

// ============================================================================
// Global State
// ============================================================================
volatile unsigned long flowPulseCount = 0;

unsigned long lastSampleTimeMs = 0;
double totalVolumeLiters       = 0.0;
bool irrigationActive          = false;

// Interrupt Service Routine for water flow sensor pulses
void onFlowPulse() {
  flowPulseCount++;
}

void setRelays(bool turnOn) {
  uint8_t state = turnOn ? RELAY_ON : RELAY_OFF;
  digitalWrite(PIN_RELAY_1, state);
  digitalWrite(PIN_RELAY_2, state);
  irrigationActive = turnOn;
}

void setup() {
  Serial.begin(115200);

  // Pre-set relay outputs to OFF before enabling OUTPUT mode to avoid boot glitch
  digitalWrite(PIN_RELAY_1, RELAY_OFF);
  digitalWrite(PIN_RELAY_2, RELAY_OFF);
  pinMode(PIN_RELAY_1, OUTPUT);
  pinMode(PIN_RELAY_2, OUTPUT);
  setRelays(false);

  pinMode(PIN_SOIL_MOISTURE, INPUT);
  pinMode(PIN_FLOW_SENSOR, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(PIN_FLOW_SENSOR), onFlowPulse, RISING);

  lastSampleTimeMs = millis();

  Serial.println(F("=== Smart Irrigation & Water Flow Controller ==="));
  Serial.println(F("Pins: Flow=D2 | Soil=D3 | Relay1=D8 | Relay2=D9"));
}

void loop() {
  unsigned long now = millis();
  unsigned long elapsedMs = now - lastSampleTimeMs;

  if (elapsedMs < SAMPLE_INTERVAL_MS) {
    return;
  }

  // Safely snapshot and reset pulse counter
  noInterrupts();
  unsigned long pulses = flowPulseCount;
  flowPulseCount = 0;
  interrupts();

  lastSampleTimeMs = now;

  // Calculate flow rate (L/min) and incremental volume (L)
  float elapsedSec = elapsedMs / 1000.0f;
  float pulseFreqHz = pulses / elapsedSec;
  float flowRateLpm = pulseFreqHz / FLOW_CALIBRATION_FACTOR;
  double volumeThisWindowL = (flowRateLpm / 60.0) * elapsedSec;
  totalVolumeLiters += volumeThisWindowL;

  // Read soil moisture sensor: if DRY -> turn BOTH relays ON; if WET -> turn BOTH OFF
  bool soilNeedsWater = (digitalRead(PIN_SOIL_MOISTURE) == SOIL_DRY_STATE);

  if (soilNeedsWater) {
    if (!irrigationActive) {
      setRelays(true);
      Serial.println(F("[ACTION] Soil is DRY -> Turning BOTH relays ON"));
    }
  } else {
    if (irrigationActive) {
      setRelays(false);
      Serial.println(F("[ACTION] Soil is WET -> Turning BOTH relays OFF"));
    }
  }

  // Print telemetry
  Serial.print(F("Soil: "));
  Serial.print(soilNeedsWater ? F("DRY") : F("WET"));
  Serial.print(F(" | Relays(8,9): "));
  Serial.print(irrigationActive ? F("ON ") : F("OFF"));
  Serial.print(F(" | Flow: "));
  Serial.print(flowRateLpm, 2);
  Serial.print(F(" L/min | Total: "));
  Serial.print(totalVolumeLiters, 3);
  Serial.println(F(" L"));
}
