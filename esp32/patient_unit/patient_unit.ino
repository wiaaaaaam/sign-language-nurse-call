// =====================================================================
//  PATIENT UNIT - Smart Sign Language Nurse Call System
// ---------------------------------------------------------------------
//  Plugged into the laptop by USB. When detect.py recognises a sign,
//  it sends the sign name over USB (e.g. "Water"). This board adds the
//  room number and sends the request wirelessly (ESP-NOW) to the nurse
//  station. It replies to the laptop with "OK <sign>" or "FAIL <sign>".
// =====================================================================

#include <WiFi.h>
#include <esp_now.h>
#include <esp_idf_version.h>

// ----------- Settings -----------
const char ROOM[] = "3";   // room number of this bed (max 7 characters)

// MAC address of the NURSE STATION board (58:2A:BD:D8:F5:74)
uint8_t nurseMac[] = {0x58, 0x2A, 0xBD, 0xD8, 0xF5, 0x74};

const int LED_PIN = 2;     // built-in LED flashes when a request is sent
const int MAX_TRIES = 3;   // resend attempts if the nurse station doesn't confirm

// Message format - must be identical in nurse_station.ino
struct AlertMsg {
  char room[8];
  char sign[16];
};

volatile int sendResult = -1;   // -1 = waiting, 0 = delivered, 1 = failed
String inputLine;

// Called after each send with the delivery result
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 5, 0)
void onSent(const esp_now_send_info_t *info, esp_now_send_status_t status) {
#else
void onSent(const uint8_t *mac, esp_now_send_status_t status) {
#endif
  sendResult = (status == ESP_NOW_SEND_SUCCESS) ? 0 : 1;
}

bool sendAlert(const char *sign) {
  AlertMsg msg = {};
  strncpy(msg.room, ROOM, sizeof(msg.room) - 1);
  strncpy(msg.sign, sign, sizeof(msg.sign) - 1);

  for (int attempt = 1; attempt <= MAX_TRIES; attempt++) {
    sendResult = -1;
    if (esp_now_send(nurseMac, (uint8_t *)&msg, sizeof(msg)) == ESP_OK) {
      unsigned long start = millis();
      while (sendResult == -1 && millis() - start < 300) delay(5);
      if (sendResult == 0) return true;
    }
    delay(100);
  }
  return false;
}

void handleLine(String line) {
  line.trim();
  if (line.length() == 0) return;

  if (line == "PING") {              // used by detect.py to check the connection
    Serial.println("PONG");
    return;
  }

  digitalWrite(LED_PIN, HIGH);
  bool ok = sendAlert(line.c_str());
  digitalWrite(LED_PIN, LOW);

  Serial.print(ok ? "OK " : "FAIL ");
  Serial.println(line);
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_PIN, OUTPUT);
  WiFi.mode(WIFI_STA);

  if (esp_now_init() != ESP_OK) {
    Serial.println("ERROR ESP-NOW failed to start");
    return;
  }
  esp_now_register_send_cb(onSent);

  esp_now_peer_info_t peer = {};
  memcpy(peer.peer_addr, nurseMac, 6);
  peer.channel = 0;
  peer.encrypt = false;
  if (esp_now_add_peer(&peer) != ESP_OK) {
    Serial.println("ERROR could not add nurse station");
    return;
  }

  Serial.print("READY room=");
  Serial.println(ROOM);
}

void loop() {
  // Read text from the laptop, one line at a time
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      handleLine(inputLine);
      inputLine = "";
    } else if (inputLine.length() < 32) {
      inputLine += c;
    }
  }
}
