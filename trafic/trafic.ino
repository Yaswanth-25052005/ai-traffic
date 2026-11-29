
#include <WiFi.h>
#include <PubSubClient.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <ESP32Servo.h>
#include <ctype.h>

// =====================================================
// 1. WIFI AND MQTT CONFIGURATION
// =====================================================

// Enter your Wi-Fi credentials locally.
// Do not share your actual password.
const char* WIFI_SSID = "ARISE";
const char* WIFI_PASSWORD = "1234567890";

// Laptop running Mosquitto
const char* MQTT_BROKER = "192.168.29.141";
const uint16_t MQTT_PORT = 1883;

const char* DEVICE_ID = "ESP32_TRAFFIC_01";
const char* MQTT_CLIENT_ID = "ESP32_TRAFFIC_01";

// =====================================================
// 2. MQTT TOPICS
// =====================================================

// ESP32 -> Backend
const char* TOPIC_STATUS =
  "traffic/esp32/status";

const char* TOPIC_TELEMETRY =
  "traffic/esp32/telemetry";

const char* TOPIC_IR1 =
  "traffic/esp32/sensor/ir1";

const char* TOPIC_IR2 =
  "traffic/esp32/sensor/ir2";

const char* TOPIC_SIGNAL =
  "traffic/esp32/sensor/traffic_light";

const char* TOPIC_ACK =
  "traffic/esp32/ack";

// Backend -> ESP32
const char* TOPIC_CONTROL_SIGNAL =
  "traffic/esp32/control/traffic_light";

const char* TOPIC_CONTROL_LED =
  "traffic/esp32/control/led";

const char* TOPIC_CONTROL_LCD =
  "traffic/esp32/control/lcd";

const char* TOPIC_CONTROL_BARRIER =
  "traffic/esp32/control/barrier";

// =====================================================
// 3. GPIO CONFIGURATION
// =====================================================

#define RED_LED       25
#define YELLOW_LED    26
#define GREEN_LED     27

#define IR_SENSOR_1   32
#define IR_SENSOR_2   33

#define SERVO_PIN     18

#define LCD_SDA       21
#define LCD_SCL       22

#define IR_ACTIVE     LOW

// Assumes active-HIGH LED wiring.
// Change only if your LED module is active-LOW.
#define LED_ON        HIGH
#define LED_OFF       LOW

// =====================================================
// 4. TIMING CONFIGURATION
// =====================================================

const unsigned long DEBOUNCE_TIME = 300;
const unsigned long TELEMETRY_INTERVAL = 10000;
const unsigned long MQTT_RETRY_INTERVAL = 3000;
const unsigned long WIFI_RETRY_INTERVAL = 10000;

// =====================================================
// 5. OBJECTS
// =====================================================

WiFiClient wifiClient;
PubSubClient mqttClient(wifiClient);

LiquidCrystal_I2C* lcd = nullptr;
Servo barrierServo;

// =====================================================
// 6. GLOBAL VARIABLES
// =====================================================

unsigned long vehicleCount = 0;

unsigned long lastIR1Time = 0;
unsigned long lastIR2Time = 0;

unsigned long lastTelemetryTime = 0;
unsigned long lastMQTTAttempt = 0;
unsigned long lastWiFiRetry = 0;

bool previousIR1 = false;
bool previousIR2 = false;

bool lcdReady = false;
bool servoReady = false;

int barrierPosition = 0;

// '?' means that no single traffic signal is currently active.
char currentSignal = 'R';

// =====================================================
// 7. SIGNAL NAME
// =====================================================

const char* signalName(char signal) {

  switch (signal) {

    case 'R': return "RED";
    case 'Y': return "YELLOW";
    case 'G': return "GREEN";

    default: return "UNKNOWN";
  }
}

// =====================================================
// 8. LCD INITIALIZATION
// =====================================================

void initializeLCD() {

  Wire.begin(LCD_SDA, LCD_SCL);

  byte addresses[] = {0x27, 0x3F};
  byte foundAddress = 0;

  Serial.println("SCANNING I2C LCD...");

  for (byte i = 0; i < 2; i++) {

    Wire.beginTransmission(addresses[i]);

    if (Wire.endTransmission() == 0) {

      foundAddress = addresses[i];
      break;
    }
  }

  if (foundAddress == 0) {

    Serial.println("LCD NOT FOUND ON I2C");
    Serial.println("LCD FUNCTIONS DISABLED");

    lcdReady = false;
    return;
  }

  lcd = new LiquidCrystal_I2C(foundAddress, 16, 2);

  lcd->init();
  lcd->backlight();
  lcd->clear();

  lcdReady = true;

  lcd->setCursor(0, 0);
  lcd->print("SMART TRAFFIC");

  lcd->setCursor(0, 1);
  lcd->print("SYSTEM READY");

  Serial.print("LCD FOUND AT 0x");
  Serial.println(foundAddress, HEX);
}

// =====================================================
// 9. LCD DISPLAY FUNCTIONS
// =====================================================

void showLCDMessage(String line1, String line2 = "") {

  if (!lcdReady || lcd == nullptr) {

    Serial.println("LCD UNAVAILABLE");
    return;
  }

  if (line1.length() == 0) {

    Serial.println("LCD EMPTY MESSAGE REJECTED");
    return;
  }

  lcd->clear();

  lcd->setCursor(0, 0);
  lcd->print(line1.substring(0, 16));

  lcd->setCursor(0, 1);
  lcd->print(line2.substring(0, 16));
}

void updateLCD() {

  if (!lcdReady || lcd == nullptr) {
    return;
  }

  lcd->setCursor(0, 0);
  lcd->print("SIGNAL: ");
  lcd->print(signalName(currentSignal));
  lcd->print("       ");

  lcd->setCursor(0, 1);
  lcd->print("Vehicles: ");
  lcd->print(vehicleCount);
  lcd->print("     ");
}

// =====================================================
// 10. TRAFFIC LIGHT CONTROL
// =====================================================

void allLightsOff() {

  digitalWrite(RED_LED, LED_OFF);
  digitalWrite(YELLOW_LED, LED_OFF);
  digitalWrite(GREEN_LED, LED_OFF);
}

void setTrafficLight(char signal, bool publish = true) {

  signal = toupper((unsigned char)signal);

  int selectedPin = -1;

  switch (signal) {

    case 'R':
      selectedPin = RED_LED;
      break;

    case 'Y':
      selectedPin = YELLOW_LED;
      break;

    case 'G':
      selectedPin = GREEN_LED;
      break;

    default:

      Serial.println("INVALID TRAFFIC SIGNAL");
      return;
  }

  // Switch off all other lights first.
  allLightsOff();

  // Switch on the requested light.
  digitalWrite(selectedPin, LED_ON);

  currentSignal = signal;

  Serial.print("TRAFFIC SIGNAL EXECUTED: ");
  Serial.println(signalName(currentSignal));

  updateLCD();

  // Publish actual signal state.
  if (publish && mqttClient.connected()) {

    char payload[160];

    snprintf(
      payload,
      sizeof(payload),
      "{\"device_id\":\"%s\",\"signal\":\"%s\"}",
      DEVICE_ID,
      signalName(currentSignal)
    );

    mqttClient.publish(TOPIC_SIGNAL, payload);
  }
}

// =====================================================
// 11. INDIVIDUAL LED CONTROL
// =====================================================

int getLedPin(String color) {

  color.toUpperCase();

  if (color == "RED") return RED_LED;
  if (color == "YELLOW") return YELLOW_LED;
  if (color == "GREEN") return GREEN_LED;

  return -1;
}

void controlIndividualLED(String color, String state) {

  color.toUpperCase();
  state.toUpperCase();

  int pin = getLedPin(color);

  if (pin < 0) {
    Serial.println("INVALID LED COLOR");
    return;
  }

  if (state == "ON") {

    // Maintain mutually exclusive traffic lights.
    char signal = 'R';

    if (color == "YELLOW") signal = 'Y';
    if (color == "GREEN") signal = 'G';

    setTrafficLight(signal);

  }
  else if (state == "OFF") {

    digitalWrite(pin, LED_OFF);

    if (
      (color == "RED" && currentSignal == 'R') ||
      (color == "YELLOW" && currentSignal == 'Y') ||
      (color == "GREEN" && currentSignal == 'G')
    ) {

      currentSignal = '?';

      if (mqttClient.connected()) {

        char payload[160];

        snprintf(
          payload,
          sizeof(payload),
          "{\"device_id\":\"%s\",\"signal\":\"UNKNOWN\"}",
          DEVICE_ID
        );

        mqttClient.publish(TOPIC_SIGNAL, payload);
      }

      updateLCD();
    }

    Serial.print(color);
    Serial.println(" LED TURNED OFF");
  }
}

// =====================================================
// 12. SERVO BARRIER CONTROL
// =====================================================

void openBarrier() {

  if (!servoReady) {

    Serial.println("SERVO NOT AVAILABLE");
    return;
  }

  barrierServo.write(90);
  barrierPosition = 90;

  Serial.println("BARRIER OPEN");
}

void closeBarrier() {

  if (!servoReady) {

    Serial.println("SERVO NOT AVAILABLE");
    return;
  }

  barrierServo.write(0);
  barrierPosition = 0;

  Serial.println("BARRIER CLOSED");
}

// =====================================================
// 13. MQTT STATUS AND TELEMETRY
// =====================================================

void publishStatus(const char* status) {

  if (!mqttClient.connected()) return;

  char payload[160];

  snprintf(
    payload,
    sizeof(payload),
    "{\"device_id\":\"%s\",\"status\":\"%s\"}",
    DEVICE_ID,
    status
  );

  mqttClient.publish(TOPIC_STATUS, payload, true);
}

void publishTelemetry() {

  if (!mqttClient.connected()) return;

  char payload[300];

  snprintf(
    payload,
    sizeof(payload),
    "{\"device_id\":\"%s\",\"rssi\":%d,\"uptime\":%lu,\"free_heap\":%u,\"vehicle_count\":%lu,\"signal\":\"%s\"}",
    DEVICE_ID,
    WiFi.RSSI(),
    millis() / 1000UL,
    ESP.getFreeHeap(),
    vehicleCount,
    signalName(currentSignal)
  );

  mqttClient.publish(TOPIC_TELEMETRY, payload);

  Serial.print("TELEMETRY: ");
  Serial.println(payload);
}

// =====================================================
// 14. IR SENSOR EVENTS
// =====================================================

void publishSensorEvent(
  const char* topic,
  const char* sensor,
  const char* event
) {

  if (!mqttClient.connected()) return;

  char payload[200];

  snprintf(
    payload,
    sizeof(payload),
    "{\"device_id\":\"%s\",\"sensor\":\"%s\",\"event\":\"%s\",\"timestamp_ms\":%lu}",
    DEVICE_ID,
    sensor,
    event,
    millis()
  );

  mqttClient.publish(topic, payload);

  Serial.println(payload);
}

// =====================================================
// 15. SIMPLE JSON VALUE EXTRACTION
// =====================================================

// Intended for simple JSON string fields used by this firmware.
// Supports ordinary text without escaped quotation marks.

String jsonValue(String json, String key) {

  String searchKey = "\"" + key + "\"";

  int keyPosition = json.indexOf(searchKey);

  if (keyPosition < 0) return "";

  int colonPosition = json.indexOf(':', keyPosition);

  if (colonPosition < 0) return "";

  int start = colonPosition + 1;

  while (
    start < json.length() &&
    isspace((unsigned char)json[start])
  ) {
    start++;
  }

  if (start >= json.length()) return "";

  if (json[start] == '"') {

    start++;

    int end = json.indexOf('"', start);

    if (end < 0) return "";

    return json.substring(start, end);
  }

  int end = json.indexOf(',', start);

  if (end < 0) {
    end = json.indexOf('}', start);
  }

  if (end < 0) return "";

  String value = json.substring(start, end);

  value.trim();

  return value;
}

// =====================================================
// 16. MQTT ACKNOWLEDGEMENT
// =====================================================

void publishACK(
  String commandId,
  const char* status,
  const char* result
) {

  if (!mqttClient.connected()) return;

  char payload[300];

  snprintf(
    payload,
    sizeof(payload),
    "{\"device_id\":\"%s\",\"command_id\":\"%s\",\"status\":\"%s\",\"message\":\"%s\"}",
    DEVICE_ID,
    commandId.c_str(),
    status,
    result
  );

  mqttClient.publish(TOPIC_ACK, payload);

  Serial.print("MQTT ACK: ");
  Serial.println(payload);
}

// =====================================================
// 17. MQTT COMMAND HANDLER
// =====================================================

void mqttCallback(
  char* topic,
  byte* message,
  unsigned int length
) {

  String receivedTopic = String(topic);
  String payload = "";

  for (unsigned int i = 0; i < length; i++) {

    payload += (char)message[i];
  }

  Serial.println();
  Serial.println("================================");
  Serial.println("MQTT COMMAND RECEIVED");
  Serial.println("================================");

  Serial.print("TOPIC: ");
  Serial.println(receivedTopic);

  Serial.print("PAYLOAD: ");
  Serial.println(payload);

  String commandId = jsonValue(payload, "command_id");

  // Check target device when supplied.
  String targetDevice = jsonValue(payload, "target_device");

  if (
    targetDevice.length() > 0 &&
    targetDevice != DEVICE_ID
  ) {

    Serial.println("COMMAND TARGET MISMATCH");

    publishACK(
      commandId,
      "FAILED",
      "WRONG TARGET DEVICE"
    );

    return;
  }

  // ===========================================
  // TRAFFIC LIGHT COMMAND
  // ===========================================

  if (receivedTopic == TOPIC_CONTROL_SIGNAL) {

    String signal = jsonValue(payload, "value");

    if (signal == "") {
      signal = jsonValue(payload, "signal");
    }

    if (signal == "") {
      signal = jsonValue(payload, "state");
    }

    signal.toUpperCase();

    if (signal == "RED") {

      setTrafficLight('R');

      publishACK(
        commandId,
        "EXECUTED",
        "RED SIGNAL SET"
      );
    }
    else if (signal == "YELLOW") {

      setTrafficLight('Y');

      publishACK(
        commandId,
        "EXECUTED",
        "YELLOW SIGNAL SET"
      );
    }
    else if (signal == "GREEN") {

      setTrafficLight('G');

      publishACK(
        commandId,
        "EXECUTED",
        "GREEN SIGNAL SET"
      );
    }
    else {

      Serial.println("INVALID TRAFFIC SIGNAL VALUE");

      publishACK(
        commandId,
        "FAILED",
        "INVALID TRAFFIC SIGNAL"
      );
    }
  }

  // ===========================================
  // INDIVIDUAL LED COMMAND
  // ===========================================

  else if (receivedTopic == TOPIC_CONTROL_LED) {

    String color = jsonValue(payload, "color");

    if (color == "") {
      color = jsonValue(payload, "led");
    }

    String state = jsonValue(payload, "value");

    if (state == "") {
      state = jsonValue(payload, "state");
    }

    color.toUpperCase();
    state.toUpperCase();

    if (
      getLedPin(color) >= 0 &&
      (state == "ON" || state == "OFF")
    ) {

      controlIndividualLED(color, state);

      publishACK(
        commandId,
        "EXECUTED",
        "LED COMMAND PROCESSED"
      );
    }
    else {

      Serial.println("INVALID LED COMMAND");

      publishACK(
        commandId,
        "FAILED",
        "INVALID LED COLOR OR STATE"
      );
    }
  }

  // ===========================================
  // LCD COMMAND
  // ===========================================

  else if (receivedTopic == TOPIC_CONTROL_LCD) {

    String line1 = jsonValue(payload, "text");

    if (line1 == "") {
      line1 = jsonValue(payload, "message");
    }

    if (line1 == "") {
      line1 = jsonValue(payload, "line1");
    }

    String line2 = jsonValue(payload, "line2");

    if (!lcdReady || lcd == nullptr) {

      Serial.println("LCD NOT READY");

      publishACK(
        commandId,
        "FAILED",
        "LCD NOT AVAILABLE"
      );
    }
    else if (line1.length() == 0) {

      Serial.println("LCD MESSAGE EMPTY");

      publishACK(
        commandId,
        "FAILED",
        "EMPTY LCD MESSAGE"
      );
    }
    else {

      showLCDMessage(line1, line2);

      Serial.println("LCD MESSAGE SENT TO DISPLAY");

      publishACK(
        commandId,
        "EXECUTED",
        "LCD MESSAGE SENT"
      );
    }
  }

  // ===========================================
  // MANUAL BARRIER COMMAND
  // ===========================================

  else if (receivedTopic == TOPIC_CONTROL_BARRIER) {

    String command = jsonValue(payload, "command");
    String action = jsonValue(payload, "action");

    command.toUpperCase();
    action.toUpperCase();

    // Determine requested barrier movement independently of command wrapper
    String targetAction = "";

    if (command == "SET_BARRIER" || command == "BARRIER" || command == "") {
      if (action == "OPEN" || action == "CLOSE") {
        targetAction = action;
      }
    } else if (command == "OPEN" || command == "CLOSE") {
      targetAction = command;
    }

    if (targetAction == "OPEN") {

      if (servoReady) {

        openBarrier();

        publishACK(
          commandId,
          "ACKNOWLEDGED",
          "BARRIER OPEN"
        );
      }
      else {

        Serial.println("SERVO NOT READY FOR OPEN");

        publishACK(
          commandId,
          "FAILED",
          "SERVO NOT AVAILABLE"
        );
      }
    }
    else if (targetAction == "CLOSE") {

      if (servoReady) {

        closeBarrier();

        publishACK(
          commandId,
          "ACKNOWLEDGED",
          "BARRIER CLOSED"
        );
      }
      else {

        Serial.println("SERVO NOT READY FOR CLOSE");

        publishACK(
          commandId,
          "FAILED",
          "SERVO NOT AVAILABLE"
        );
      }
    }
    else {

      Serial.println("INVALID BARRIER COMMAND OR ACTION");

      publishACK(
        commandId,
        "FAILED",
        "INVALID BARRIER COMMAND"
      );
    }
  }
}

// =====================================================
// 18. MQTT SUBSCRIPTIONS
// =====================================================

void subscribeMQTTTopics() {

  bool signalSubscribed =
    mqttClient.subscribe(TOPIC_CONTROL_SIGNAL);

  bool ledSubscribed =
    mqttClient.subscribe(TOPIC_CONTROL_LED);

  bool lcdSubscribed =
    mqttClient.subscribe(TOPIC_CONTROL_LCD);

  bool barrierSubscribed =
    mqttClient.subscribe(TOPIC_CONTROL_BARRIER);

  Serial.println("MQTT SUBSCRIPTION RESULTS");

  Serial.print("TRAFFIC LIGHT: ");
  Serial.println(signalSubscribed ? "OK" : "FAILED");

  Serial.print("LED: ");
  Serial.println(ledSubscribed ? "OK" : "FAILED");

  Serial.print("LCD: ");
  Serial.println(lcdSubscribed ? "OK" : "FAILED");

  Serial.print("BARRIER: ");
  Serial.println(barrierSubscribed ? "OK" : "FAILED");
}

// =====================================================
// 19. MQTT CONNECTION
// =====================================================

void connectMQTT() {

  if (mqttClient.connected()) return;

  unsigned long now = millis();

  if (now - lastMQTTAttempt < MQTT_RETRY_INTERVAL) {
    return;
  }

  lastMQTTAttempt = now;

  Serial.print("CONNECTING TO MQTT: ");
  Serial.println(MQTT_BROKER);

  const char* willMessage =
    "{\"device_id\":\"ESP32_TRAFFIC_01\",\"status\":\"OFFLINE\"}";

  bool connected = mqttClient.connect(
    MQTT_CLIENT_ID,
    TOPIC_STATUS,
    1,
    true,
    willMessage
  );

  if (connected) {

    Serial.println("MQTT CONNECTED");

    subscribeMQTTTopics();

    publishStatus("ONLINE");

    publishTelemetry();

    showLCDMessage(
      "MQTT CONNECTED",
      "SYSTEM ONLINE"
    );
  }
  else {

    Serial.print("MQTT CONNECTION FAILED: ");
    Serial.println(mqttClient.state());
  }
}

// =====================================================
// 20. WIFI CONNECTION
// =====================================================

void connectWiFi() {

  Serial.println();
  Serial.print("CONNECTING TO WIFI: ");
  Serial.println(WIFI_SSID);

  WiFi.mode(WIFI_STA);

  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  unsigned long startTime = millis();

  while (
    WiFi.status() != WL_CONNECTED &&
    millis() - startTime < 20000
  ) {

    delay(500);

    Serial.print(".");
  }

  Serial.println();

  if (WiFi.status() == WL_CONNECTED) {

    Serial.println("WIFI CONNECTED");

    Serial.print("ESP32 IP: ");
    Serial.println(WiFi.localIP());

    Serial.print("RSSI: ");
    Serial.println(WiFi.RSSI());
  }
  else {

    Serial.println("WIFI CONNECTION FAILED");
    Serial.println("AUTOMATIC RETRY ENABLED");
  }
}

// =====================================================
// 21. IR SENSOR PROCESSING
// =====================================================

void checkIRSensors() {

  unsigned long now = millis();

  bool ir1Detected =
    digitalRead(IR_SENSOR_1) == IR_ACTIVE;

  bool ir2Detected =
    digitalRead(IR_SENSOR_2) == IR_ACTIVE;

  // IR1 vehicle entry
  if (
    ir1Detected &&
    !previousIR1 &&
    now - lastIR1Time >= DEBOUNCE_TIME
  ) {

    vehicleCount++;

    lastIR1Time = now;

    Serial.print("IR1 DETECTED | VEHICLE COUNT: ");
    Serial.println(vehicleCount);

    publishSensorEvent(
      TOPIC_IR1,
      "IR1",
      "ACTIVE"
    );

    updateLCD();
  }

  // IR2 second sensor
  if (
    ir2Detected &&
    !previousIR2 &&
    now - lastIR2Time >= DEBOUNCE_TIME
  ) {

    lastIR2Time = now;

    Serial.println("IR2 DETECTED");

    publishSensorEvent(
      TOPIC_IR2,
      "IR2",
      "ACTIVE"
    );
  }

  previousIR1 = ir1Detected;
  previousIR2 = ir2Detected;
}

// =====================================================
// 22. SERIAL COMMANDS
// =====================================================

void checkSerialCommands() {

  while (Serial.available() > 0) {

    char command = Serial.read();

    if (
      command == '\r' ||
      command == '\n' ||
      command == ' '
    ) {
      continue;
    }

    command = toupper((unsigned char)command);

    switch (command) {

      case 'R':
      case 'Y':
      case 'G':

        setTrafficLight(command);
        break;

      case 'O':

        openBarrier();
        break;

      case 'C':

        closeBarrier();
        break;

      case 'S':

        Serial.println("SYSTEM STATUS");

        Serial.print("VEHICLE COUNT: ");
        Serial.println(vehicleCount);

        Serial.print("SIGNAL: ");
        Serial.println(signalName(currentSignal));

        Serial.print("BARRIER POSITION: ");
        Serial.println(barrierPosition);

        Serial.print("LCD: ");
        Serial.println(lcdReady ? "READY" : "NOT READY");

        Serial.print("SERVO: ");
        Serial.println(servoReady ? "READY" : "NOT READY");

        Serial.print("WIFI: ");
        Serial.println(
          WiFi.status() == WL_CONNECTED
          ? "CONNECTED"
          : "DISCONNECTED"
        );

        Serial.print("MQTT: ");
        Serial.println(
          mqttClient.connected()
          ? "CONNECTED"
          : "DISCONNECTED"
        );

        break;

      case '0':

        vehicleCount = 0;

        updateLCD();

        Serial.println("VEHICLE COUNT RESET");

        break;
    }
  }
}

// =====================================================
// 23. SETUP
// =====================================================

void setup() {

  Serial.begin(115200);

  delay(1000);

  Serial.println();
  Serial.println("====================================");
  Serial.println(" AI SMART TRAFFIC VIOLATION SYSTEM");
  Serial.println(" PHYSICAL ESP32 CONTROLLER");
  Serial.println("====================================");

  // GPIO initialization

  pinMode(RED_LED, OUTPUT);
  pinMode(YELLOW_LED, OUTPUT);
  pinMode(GREEN_LED, OUTPUT);

  allLightsOff();

  pinMode(IR_SENSOR_1, INPUT_PULLUP);
  pinMode(IR_SENSOR_2, INPUT_PULLUP);

  previousIR1 =
    digitalRead(IR_SENSOR_1) == IR_ACTIVE;

  previousIR2 =
    digitalRead(IR_SENSOR_2) == IR_ACTIVE;

  Serial.println("GPIO INITIALIZED");

  // LCD initialization

  initializeLCD();

  // Servo initialization

  barrierServo.setPeriodHertz(50);

  int servoChannel =
    barrierServo.attach(SERVO_PIN, 500, 2400);

  servoReady = (servoChannel >= 0);

  if (servoReady) {

    Serial.println("SERVO INITIALIZED");

    closeBarrier();
  }
  else {

    Serial.println("SERVO INITIALIZATION FAILED");
  }

  // Initial traffic signal

  setTrafficLight('R', false);

  // Wi-Fi connection

  connectWiFi();

  // MQTT configuration

  mqttClient.setServer(MQTT_BROKER, MQTT_PORT);

  mqttClient.setCallback(mqttCallback);

  mqttClient.setKeepAlive(30);

  mqttClient.setSocketTimeout(5);

  mqttClient.setBufferSize(512);

  // MQTT connection attempt

  connectMQTT();

  updateLCD();

  Serial.println();
  Serial.println("====================================");
  Serial.println("ESP32 INITIALIZATION COMPLETED");
  Serial.println("====================================");

  Serial.println("SERIAL COMMANDS:");
  Serial.println("R = RED");
  Serial.println("Y = YELLOW");
  Serial.println("G = GREEN");
  Serial.println("O = OPEN BARRIER");
  Serial.println("C = CLOSE BARRIER");
  Serial.println("S = SYSTEM STATUS");
  Serial.println("0 = RESET VEHICLE COUNT");
}

// =====================================================
// 24. MAIN LOOP
// =====================================================

void loop() {

  // Wi-Fi reconnection

  if (WiFi.status() != WL_CONNECTED) {

    if (
      millis() - lastWiFiRetry >= WIFI_RETRY_INTERVAL
    ) {

      lastWiFiRetry = millis();

      Serial.println("RECONNECTING WIFI...");

      WiFi.disconnect();

      WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    }
  }

  // MQTT connection maintenance

  if (WiFi.status() == WL_CONNECTED) {

    if (!mqttClient.connected()) {

      connectMQTT();
    }

    mqttClient.loop();
  }

  // Sensor processing

  checkIRSensors();

  // Serial commands

  checkSerialCommands();

  // Periodic telemetry

  if (
    mqttClient.connected() &&
    millis() - lastTelemetryTime >= TELEMETRY_INTERVAL
  ) {

    lastTelemetryTime = millis();

    publishTelemetry();
  }

  delay(10);
}
