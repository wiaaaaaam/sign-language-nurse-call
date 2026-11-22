// =====================================================================
//  PATIENT UNIT - Smart Sign Language Nurse Call System  (v3)
// ---------------------------------------------------------------------
//  Plugged into the laptop by USB. detect.py sends each message with
//  its request number; this board adds the room number and sends it
//  wirelessly (ESP-NOW) to the nurse station.
//
//  Lines from the laptop            Replies to the laptop
//    PING                             PONG <room>
//    ROOM <room>                      ROOM OK <room>  /  ROOM ERROR
//    MSG <id> <text>                  OK <id>  /  FAIL <id>
//    CHECK                            STATION OK  /  STATION FAIL
//  When the nurse presses the button: ACK <id>
//
//  v3: the room number is set from the bedside setup screen and saved
//  in the board's memory (kept after unplugging). Messages carry a
//  request number so acknowledgements always match the right message,
//  however long the text is. CHECK tells the laptop whether the nurse
//  station is reachable, for the dashboard's status pills.
// =====================================================================

#include <WiFi.h>
#include <esp_now.h>
#include <esp_idf_version.h>
#include <Preferences.h>

// ----------- Settings -----------
const char DEFAULT_ROOM[] = "3";   // used until a room is set from the setup screen

// MAC address of the NURSE STATION board (58:2A:BD:D8:F5:74)
uint8_t nurseMac[] = {0x58, 0x2A, 0xBD, 0xD8, 0xF5, 0x74};

const int LED_PIN = 2;     // built-in LED flashes when a message is sent
const int MAX_TRIES = 3;   // resend attempts if the nurse station doesn't confirm

// Message format - must be identical in nurse_station2.ino
enum : uint8_t { MSG_ALERT = 1, MSG_ACK = 2, MSG_CHECK = 3 };

struct AlertMsg {
  uint8_t type;      // MSG_ALERT / MSG_CHECK (patient -> nurse) or MSG_ACK (nurse -> patient)
  uint32_t id;       // request number from the database
  char room[8];
  char text[32];
};

Preferences prefs;
char room[8];

volatile int sendResult = -1;   // -1 = waiting, 0 = delivered, 1 = failed
QueueHandle_t acks;             // acknowledgements from the radio, printed in loop()
String inputLine;

// Called after each send with the delivery result
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 5, 0)
void onSent(const esp_now_send_info_t *info, esp_now_send_status_t status) {
#else
void onSent(const uint8_t *mac, esp_now_send_status_t status) {
#endif
  sendResult = (status == ESP_NOW_SEND_SUCCESS) ? 0 : 1;
}

// Called when the nurse station sends something back
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 0, 0)
void onReceive(const esp_now_recv_info_t *info, const uint8_t *data, int len) {
#else
void onReceive(const uint8_t *mac, const uint8_t *data, int len) {
#endif
  if (len != sizeof(AlertMsg)) return;
  AlertMsg m;
  memcpy(&m, data, sizeof(m));
  if (m.type != MSG_ACK) return;
  xQueueSend(acks, &m.id, 0);
}

// Sends one message and waits for the radio to confirm it arrived
bool sendToStation(const AlertMsg &msg, int tries) {
  for (int attempt = 1; attempt <= tries; attempt++) {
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

bool validRoom(const String &value) {
  if (value.length() < 1 || value.length() > 7) return false;
  for (unsigned int i = 0; i < value.length(); i++) {
    if (!isalnum((unsigned char)value[i])) return false;
  }
  return true;
}

void handleLine(String line) {
  line.trim();
  if (line.length() == 0) return;

  if (line == "PING") {                       // detect.py checking the connection
    Serial.print("PONG ");
    Serial.println(room);
    return;
  }

  if (line == "CHECK") {                      // is the nurse station reachable?
    AlertMsg msg = {};
    msg.type = MSG_CHECK;
    strncpy(msg.room, room, sizeof(msg.room) - 1);
    Serial.println(sendToStation(msg, 1) ? "STATION OK" : "STATION FAIL");
    return;
  }

  if (line.startsWith("ROOM ")) {             // set from the bedside setup screen
    String value = line.substring(5);
    value.trim();
    value.toUpperCase();
    if (!validRoom(value)) {
      Serial.println("ROOM ERROR");
      return;
    }
    strncpy(room, value.c_str(), sizeof(room) - 1);
    room[sizeof(room) - 1] = '\0';
    prefs.putString("room", room);
    Serial.print("ROOM OK ");
    Serial.println(room);
    return;
  }

  if (line.startsWith("MSG ")) {              // MSG <id> <text>
    int space = line.indexOf(' ', 4);
    if (space < 0) return;
    AlertMsg msg = {};
    msg.type = MSG_ALERT;
    msg.id = (uint32_t)line.substring(4, space).toInt();
    strncpy(msg.room, room, sizeof(msg.room) - 1);
    strncpy(msg.text, line.substring(space + 1).c_str(), sizeof(msg.text) - 1);

    digitalWrite(LED_PIN, HIGH);
    bool ok = sendToStation(msg, MAX_TRIES);
    digitalWrite(LED_PIN, LOW);

    Serial.print(ok ? "OK " : "FAIL ");
    Serial.println(msg.id);
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_PIN, OUTPUT);
  acks = xQueueCreate(10, sizeof(uint32_t));

  prefs.begin("nursecall", false);
  String saved = prefs.getString("room", DEFAULT_ROOM);
  strncpy(room, saved.c_str(), sizeof(room) - 1);
  room[sizeof(room) - 1] = '\0';

  WiFi.mode(WIFI_STA);
  if (esp_now_init() != ESP_OK) {
    Serial.println("ERROR ESP-NOW failed to start");
    return;
  }
  esp_now_register_send_cb(onSent);
  esp_now_register_recv_cb(onReceive);

  esp_now_peer_info_t peer = {};
  memcpy(peer.peer_addr, nurseMac, 6);
  peer.channel = 0;
  peer.encrypt = false;
  if (esp_now_add_peer(&peer) != ESP_OK) {
    Serial.println("ERROR could not add nurse station");
    return;
  }

  Serial.print("READY room=");
  Serial.println(room);
}

void loop() {
  // Pass acknowledgements from the nurse station on to the laptop
  uint32_t id;
  while (acks && xQueueReceive(acks, &id, 0) == pdTRUE) {
    Serial.print("ACK ");
    Serial.println(id);
  }

  // Read text from the laptop, one line at a time
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      handleLine(inputLine);
      inputLine = "";
    } else if (inputLine.length() < 64) {
      inputLine += c;
    }
  }
}
