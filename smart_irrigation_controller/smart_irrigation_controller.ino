/*
 * Arduino-Based Smart Irrigation, Advisory & Two-Way Runoff Controller
 *
 * Exact Pin Mapping (D2 - D7):
 *   D2 : DHT22 Temperature & Humidity Sensor (DATA)
 *   D3 : Soil Moisture Sensor (DO Digital Out)
 *   D4 : Relay IN1 - Main Supply Pump / Valve
 *   D5 : Relay IN2 - Drain / Runoff Recovery Pump
 *   D6 : SG90 Micro Servo (PWM) - 3-Way Diverter Gate
 *          0 deg   = Supply Open
 *          90 deg  = Locked / Closed
 *          180 deg = Runoff Drain Open
 *   D7 : KY-018 / LM393 LDR Light Sensor (DO Digital Out)
 */

#include <Arduino.h>
#include <DHT.h>
#include <Servo.h>

// ============================================================================
// Pin Definitions (A0, D3 - D7)
// ============================================================================
constexpr uint8_t PIN_DHT           = A0; // DHT22 Data (moved to A0)
constexpr uint8_t PIN_SOIL_MOISTURE = 3;  // Soil Moisture DO
constexpr uint8_t PIN_RELAY_SUPPLY  = 4;  // Relay IN1: Main Supply Pump
constexpr uint8_t PIN_RELAY_DRAIN   = 5;  // Relay IN2: Runoff Recovery Pump
constexpr uint8_t PIN_SERVO_GATE    = 6;  // SG90 3-Way Diverter Gate
constexpr uint8_t PIN_LDR           = 7;  // LDR Light Sensor DO

// ============================================================================
// Sensor, Relay & Servo Configuration
// ============================================================================
#define DHTTYPE DHT22
DHT dht(PIN_DHT, DHTTYPE);
Servo diverterServo;

// Most 2-channel 5V optocoupled relay modules are active-LOW (LOW = ON, HIGH = OFF).
// Set to false if your relay module is active-HIGH (HIGH = ON, LOW = OFF).
constexpr bool RELAY_ACTIVE_LOW = true;
constexpr uint8_t RELAY_ON  = RELAY_ACTIVE_LOW ? LOW : HIGH;
constexpr uint8_t RELAY_OFF = RELAY_ACTIVE_LOW ? HIGH : LOW;

// Digital soil sensor: HIGH = Dry, LOW = Wet (flip to LOW if your module is inverted)
constexpr uint8_t SOIL_DRY_STATE = HIGH;

// Digital LDR module: LOW = Bright Sun, HIGH = Shade/Evening (flip if inverted)
constexpr uint8_t LDR_BRIGHT_STATE = LOW;

// Evaporation risk threshold (Bright Sun + Temp >= threshold)
constexpr float HIGH_TEMP_THRESHOLD_C = 32.0f;

// Servo angles for 3-Way Diverter Gate (15-165 avoids SG90 end-stop stalling)
constexpr int ANGLE_SUPPLY_OPEN = 15;
constexpr int ANGLE_LOCKED      = 90;
constexpr int ANGLE_DRAIN_OPEN  = 165;

// Sensing & runoff timings (DHT22 needs >= 2000 ms between reads; telemetry every 500ms)
constexpr unsigned long TELEM_INTERVAL_MS    = 500;    // 0.5-second instant telemetry TX
constexpr unsigned long DHT_INTERVAL_MS      = 2500;   // 2.5-second DHT22 read
constexpr unsigned long DRAIN_DURATION_MS    = 10000;  // 10s runoff recovery

// ============================================================================
// Global State
// ============================================================================
bool autoMode       = false;  // Default MANUAL: only monitor until farmer clicks Start/Irrigate
bool supplyOn       = false;
bool drainOn        = false;
int  servoAngle     = ANGLE_LOCKED;

unsigned long lastTelemMs  = 0;
unsigned long lastDhtMs    = 0;
unsigned long drainStartMs = 0;

void setSupplyRelay(bool on) {
  supplyOn = on;
  digitalWrite(PIN_RELAY_SUPPLY, on ? RELAY_ON : RELAY_OFF);
}

void setDrainRelay(bool on) {
  drainOn = on;
  digitalWrite(PIN_RELAY_DRAIN, on ? RELAY_ON : RELAY_OFF);
}

void setGateAngle(int angle) {
  servoAngle = constrain(angle, 0, 180);
  if (!diverterServo.attached()) {
    diverterServo.attach(PIN_SERVO_GATE);
  }
  diverterServo.write(servoAngle);
  delay(350);  // Allow servo to reach target before any DHT22 interrupt-disabled read
}

void stopAllLocked() {
  setSupplyRelay(false);
  setDrainRelay(false);
  setGateAngle(ANGLE_LOCKED);
}

void startSupplyDrip() {
  setGateAngle(ANGLE_SUPPLY_OPEN);
  setSupplyRelay(true);
  setDrainRelay(true);
}

void startRunoffDrain() {
  setSupplyRelay(false);
  setGateAngle(ANGLE_DRAIN_OPEN);
  setDrainRelay(true);
  drainStartMs = millis();
  Serial.println(F("EVENT:Excess water diverted back to storage tank."));
}

void handleSerialCommand(const String &cmd, bool soilDry, bool brightSun, float tempC) {
  if (cmd == F("MODE:AUTO")) {
    autoMode = true;
    Serial.println(F("EVENT:Switched to AUTO mode."));
  } else if (cmd == F("MODE:MANUAL")) {
    autoMode = false;
    Serial.println(F("EVENT:Switched to ADVISORY / MANUAL mode."));
  } else if (cmd == F("STOP")) {
    stopAllLocked();
    Serial.println(F("EVENT:All pumps stopped — valve locked at 90 deg."));
  } else if (cmd == F("DRAIN")) {
    startRunoffDrain();
  } else if (cmd == F("FORCE_IRRIGATE")) {
    startSupplyDrip();
    Serial.println(F("EVENT:Force Override — Servo 0 deg, Relays IN1 (D4) & IN2 (D5) ON."));
  } else if (cmd.startsWith(F("SERVO:"))) {
    int angle = cmd.substring(6).toInt();
    setGateAngle(angle);
    Serial.print(F("EVENT:Servo (D6) moved to "));
    Serial.print(servoAngle);
    Serial.println(F(" deg."));
  } else if (cmd == F("IRRIGATE")) {
    bool highEvap = brightSun && (!isnan(tempC) && tempC >= HIGH_TEMP_THRESHOLD_C);
    if (!soilDry) {
      Serial.println(F("EVENT:Blocked — Water NOT needed (soil moisture is already sufficient)."));
    } else if (highEvap) {
      Serial.println(F("EVENT:Warning — Water needed, but high evaporation right now (use Force Override)."));
    } else {
      startSupplyDrip();
      Serial.println(F("EVENT:Water NEEDED — starting root drip (Servo 0 deg, D4 & D5 ON)."));
    }
  }
}

void setup() {
  Serial.begin(115200);
  Serial.setTimeout(50);

  digitalWrite(PIN_RELAY_SUPPLY, RELAY_OFF);
  digitalWrite(PIN_RELAY_DRAIN, RELAY_OFF);
  pinMode(PIN_RELAY_SUPPLY, OUTPUT);
  pinMode(PIN_RELAY_DRAIN, OUTPUT);

  pinMode(PIN_SOIL_MOISTURE, INPUT);
  pinMode(PIN_LDR, INPUT);

  diverterServo.attach(PIN_SERVO_GATE);
  // Startup sweep so user can immediately verify servo movement on boot
  setGateAngle(ANGLE_SUPPLY_OPEN);
  setGateAngle(ANGLE_DRAIN_OPEN);
  stopAllLocked();

  dht.begin();
  lastTelemMs = millis();
  lastDhtMs   = millis();

  Serial.println(F("EVENT:Controller booted (A0=DHT22, D3=Soil, D4=IN1, D5=IN2, D6=Servo, D7=LDR)."));
}

void loop() {
  static float lastTempC = NAN;
  static float lastHum   = NAN;

  // Handle incoming commands from the dashboard
  if (Serial.available() > 0) {
    String cmd = Serial.readStringUntil('\n');
    cmd.trim();
    if (cmd.length() > 0) {
      bool freshDry = (digitalRead(PIN_SOIL_MOISTURE) == SOIL_DRY_STATE);
      bool freshSun = (digitalRead(PIN_LDR) == LDR_BRIGHT_STATE);
      handleSerialCommand(cmd, freshDry, freshSun, lastTempC);
    }
  }

  unsigned long now = millis();

  // Auto-stop runoff drain pump after DRAIN_DURATION_MS
  if (drainOn && (now - drainStartMs >= DRAIN_DURATION_MS)) {
    stopAllLocked();
    Serial.println(F("EVENT:Runoff recovery complete — valve locked at 90 deg."));
  }

  // Read DHT22 every 2.5 seconds (skip humidity read if temp failed to avoid double timeout)
  if (now - lastDhtMs >= DHT_INTERVAL_MS) {
    lastDhtMs = now;
    float t = dht.readTemperature();
    if (!isnan(t)) {
      lastTempC = t;
      float h = dht.readHumidity();
      if (!isnan(h)) lastHum = h;
    }
  }

  if (now - lastTelemMs < TELEM_INTERVAL_MS) {
    return;
  }
  lastTelemMs = now;

  // Read D3 (Soil) and D7 (LDR) every 1 second
  bool lastDry = (digitalRead(PIN_SOIL_MOISTURE) == SOIL_DRY_STATE);
  bool lastSun = (digitalRead(PIN_LDR) == LDR_BRIGHT_STATE);

  bool highEvap = lastSun && (!isnan(lastTempC) && lastTempC >= HIGH_TEMP_THRESHOLD_C);

  // AUTO mode logic
  if (autoMode && !drainOn) {
    if (lastDry && !highEvap) {
      if (!supplyOn) {
        startSupplyDrip();
        Serial.println(F("EVENT:Auto-drip started (Soil DRY, safe sun/temp)."));
      }
    } else if (lastDry && highEvap) {
      if (supplyOn) {
        stopAllLocked();
        Serial.println(F("EVENT:Auto-drip paused — high sun/evaporation risk."));
      }
    } else {
      // Soil is WET
      if (supplyOn) {
        stopAllLocked();
        Serial.println(F("EVENT:Soil is WET — supply pump stopped, valve locked at 90 deg."));
      }
    }
  }

  // Stream structured telemetry every 2 seconds
  Serial.print(F("TELEM|TEMP:"));
  if (isnan(lastTempC)) Serial.print(F("ERR"));
  else Serial.print(lastTempC, 1);

  Serial.print(F("|HUM:"));
  if (isnan(lastHum)) Serial.print(F("ERR"));
  else Serial.print(lastHum, 1);

  Serial.print(F("|SOIL:"));
  Serial.print(lastDry ? F("DRY") : F("WET"));

  Serial.print(F("|LDR:"));
  Serial.print(lastSun ? F("BRIGHT") : F("SHADE"));

  Serial.print(F("|IN1:"));
  Serial.print(supplyOn ? F("ON") : F("OFF"));

  Serial.print(F("|IN2:"));
  Serial.print(drainOn ? F("ON") : F("OFF"));

  Serial.print(F("|SERVO:"));
  Serial.print(servoAngle);

  Serial.print(F("|MODE:"));
  Serial.println(autoMode ? F("AUTO") : F("MANUAL"));
}
