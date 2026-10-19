// =====================================================================
//  NURSE STATION - Smart Sign Language Nurse Call System
// ---------------------------------------------------------------------
//  Receives requests from patient units (ESP-NOW), shows them on the
//  LCD, and beeps until a nurse presses the acknowledge button.
//  Several requests are queued; each button press clears the current
//  one and shows the next.
//
//  Wiring:  LCD 1602 I2C: GND-GND, VCC-VIN, SDA-D21, SCL-D22
//           Buzzer:       red-D25, black-GND
//           Button:       one leg-D26, diagonal leg-GND
// =====================================================================

#include <WiFi.h>
#include <esp_now.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

// ----------- Pins & settings -----------
const int BUZZER_PIN = 25;
const int BUTTON_PIN = 26;
const int LED_PIN = 2;

const int MAX_REQUESTS = 10;             // how many requests can wait in the queue
const unsigned long NEW_BEEP_MS = 600;   // long beep when a new request arrives
const unsigned long REMINDER_MS = 2000;  // short reminder beep every 2 s until acknowledged
const unsigned long REMINDER_BEEP_MS = 150;

// Message format - must be identical in patient_unit.ino
struct AlertMsg {
  char room[8];
  char sign[16];
};

struct Request {
  AlertMsg msg;
  unsigned long receivedAt;
};

QueueHandle_t incoming;                 // hands messages from the radio to loop()
Request requests[MAX_REQUESTS];
int requestCount = 0;

LiquidCrystal_I2C *lcd = nullptr;
bool screenNeedsUpdate = true;
unsigned long lastScreenUpdate = 0;

unsigned long buzzerOffAt = 0;
unsigned long lastReminder = 0;

bool lastReading = HIGH, buttonState = HIGH;
unsigned long lastButtonChange = 0;

// ---------- Radio: called automatically when a message arrives ----------
void onReceive(const esp_now_recv_info_t *info, const uint8_t *data, int len) {
  if (len != sizeof(AlertMsg)) return;      // ignore anything that isn't ours
  AlertMsg m;
  memcpy(&m, data, sizeof(m));
  m.room[sizeof(m.room) - 1] = '\0';
  m.sign[sizeof(m.sign) - 1] = '\0';
  xQueueSend(incoming, &m, 0);              // handled safely in loop()
}

// ---------- Buzzer (non-blocking, so the button always responds) ----------
void beep(unsigned long ms) {
  digitalWrite(BUZZER_PIN, HIGH);
  buzzerOffAt = millis() + ms;
}

void updateBuzzer() {
  if (buzzerOffAt && millis() >= buzzerOffAt) {
    digitalWrite(BUZZER_PIN, LOW);
    buzzerOffAt = 0;
  }
  if (requestCount > 0 && millis() - lastReminder >= REMINDER_MS) {
    lastReminder = millis();
    if (!buzzerOffAt) beep(REMINDER_BEEP_MS);
  }
}

// ---------- Request queue ----------
void addRequest(const AlertMsg &m) {
  Serial.printf("Request: room %s - %s\n", m.room, m.sign);

  // Same room + same sign already waiting? Don't add it twice.
  for (int i = 0; i < requestCount; i++) {
    if (strcmp(requests[i].msg.room, m.room) == 0 &&
        strcmp(requests[i].msg.sign, m.sign) == 0) {
      beep(NEW_BEEP_MS);
      return;
    }
  }
  if (requestCount >= MAX_REQUESTS) {
    Serial.println("Queue full - request dropped");
    return;
  }
  requests[requestCount].msg = m;
  requests[requestCount].receivedAt = millis();
  requestCount++;

  beep(NEW_BEEP_MS);
  lastReminder = millis();
  screenNeedsUpdate = true;
}

void acknowledgeCurrent() {
  if (requestCount == 0) return;
  Serial.printf("Acknowledged: room %s - %s\n",
                requests[0].msg.room, requests[0].msg.sign);
  for (int i = 1; i < requestCount; i++) requests[i - 1] = requests[i];
  requestCount--;

  digitalWrite(BUZZER_PIN, LOW);
  buzzerOffAt = 0;
  lastReminder = millis();
  screenNeedsUpdate = true;
}

// ---------- Button (debounced) ----------
void updateButton() {
  bool reading = digitalRead(BUTTON_PIN);
  if (reading != lastReading) {
    lastReading = reading;
    lastButtonChange = millis();
  }
  if (millis() - lastButtonChange > 40 && reading != buttonState) {
    buttonState = reading;
    if (buttonState == LOW) acknowledgeCurrent();   // LOW = pressed
  }
}

// ---------- LCD ----------
byte findLcdAddress() {
  for (byte addr = 1; addr < 127; addr++) {
    Wire.beginTransmission(addr);
    if (Wire.endTransmission() == 0) return addr;
  }
  return 0;
}

void printLine(int row, const char *text) {
  char buf[17];
  snprintf(buf, sizeof(buf), "%-16s", text);   // pad to clear old characters
  lcd->setCursor(0, row);
  lcd->print(buf);
}

void updateScreen() {
  if (!lcd) return;
  // Redraw when something changed, and once a second for the timer
  if (!screenNeedsUpdate && millis() - lastScreenUpdate < 1000) return;
  screenNeedsUpdate = false;
  lastScreenUpdate = millis();

  if (requestCount == 0) {
    printLine(0, "Nurse Station");
    printLine(1, "No requests");
    digitalWrite(LED_PIN, LOW);
    return;
  }

  const Request &r = requests[0];
  char sign[16];
  strncpy(sign, r.msg.sign, sizeof(sign));
  sign[sizeof(sign) - 1] = '\0';
  for (char *p = sign; *p; p++) *p = toupper(*p);

  char line[32];
  snprintf(line, sizeof(line), "ROOM %s: %s", r.msg.room, sign);
  printLine(0, line);

  unsigned long secs = (millis() - r.receivedAt) / 1000;
  if (secs > 5999) secs = 5999;
  if (requestCount > 1) {
    snprintf(line, sizeof(line), "%02lu:%02lu ago  +%d", secs / 60, secs % 60, requestCount - 1);
  } else {
    snprintf(line, sizeof(line), "%02lu:%02lu ago", secs / 60, secs % 60);
  }
  printLine(1, line);
  digitalWrite(LED_PIN, HIGH);
}

// ---------- Setup & main loop ----------
void setup() {
  Serial.begin(115200);
  pinMode(BUZZER_PIN, OUTPUT);
  digitalWrite(BUZZER_PIN, LOW);
  pinMode(BUTTON_PIN, INPUT_PULLUP);
  pinMode(LED_PIN, OUTPUT);

  Wire.begin(21, 22);
  byte addr = findLcdAddress();
  if (addr) {
    lcd = new LiquidCrystal_I2C(addr, 16, 2);
    lcd->init();
    lcd->backlight();
    printLine(0, "Nurse Station");
    printLine(1, "Starting...");
  } else {
    Serial.println("No LCD found - check wiring");
  }

  incoming = xQueueCreate(MAX_REQUESTS, sizeof(AlertMsg));

  WiFi.mode(WIFI_STA);
  if (esp_now_init() != ESP_OK) {
    Serial.println("ESP-NOW failed to start");
    if (lcd) printLine(1, "Radio error!");
    return;
  }
  esp_now_register_recv_cb(onReceive);

  Serial.print("Nurse station ready. MAC: ");
  Serial.println(WiFi.macAddress());
  beep(100);
  screenNeedsUpdate = true;
}

void loop() {
  AlertMsg m;
  while (incoming && xQueueReceive(incoming, &m, 0) == pdTRUE) addRequest(m);

  updateButton();
  updateBuzzer();
  updateScreen();
  delay(5);
}
