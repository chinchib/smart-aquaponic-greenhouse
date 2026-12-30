// HUB (Arduino Mega 2560)
// Fish: Serial1 (TX1=18, RX1=19)   Plant: Serial2 (TX2=16, RX2=17)
// Climate: Serial3 (TX3=14, RX3=15)   Serial = SimulIDE Serial Port -> PC
// Extra: "SIM,FISH|PLANT|CLIM,..." lines coming from the PC (control window)
//        are forwarded to the matching zone.
const char* HUB_VER = "3";
unsigned long lastBeat = 0;
String lineF = "", lineP = "", lineC = "", linePC = "";

int lastPumpCmd = -1, lastChg = -1, lastFault = -1, lastFanCmd = -1;
String lastFishState = "", lastPlantState = "", lastClimState = "";
int fishLvl = -1;
int tankLow = 0;
unsigned long lastBlockMs = 0;

String getField(const String &s, const String &key) {
  String k = key + "=";
  int i = s.indexOf(k);
  while (i > 0 && s[i - 1] != ',') i = s.indexOf(k, i + 1);
  if (i < 0) return "";
  int start = i + k.length();
  int end = s.indexOf(',', start);
  if (end < 0) end = s.length();
  return s.substring(start, end);
}

void sendFish(const String &c)  { Serial1.println(c); Serial.println(c); }
void sendPlant(const String &c) { Serial2.println(c); Serial.println(c); }
void sendClim(const String &c)  { Serial3.println(c); Serial.println(c); }

// Rule: no irrigation while the tank is nearly empty.
// The plant zone drops a hub override after 5 s, so repeat it every 2 s.
void updateIrrigationBlock() {
  if (fishLvl < 0) return;
  int low = (fishLvl < 20) ? 1 : 0;
  if (low) {
    if (!tankLow) {
      sendPlant("CMD,PLANT,PUMP,0");                       // echoed once
      Serial.println("ALERT,PLANT,irrigation blocked: tank low");
      lastBlockMs = millis();
    } else if (millis() - lastBlockMs >= 2000) {
      Serial2.println("CMD,PLANT,PUMP,0");                 // silent repeat
      lastBlockMs = millis();
    }
  }
  tankLow = low;
}

void handleFish(const String &s) {
  String state = getField(s, "state"), turbS = getField(s, "turb");
  String chgS = getField(s, "chg"), faultS = getField(s, "fault");
  String lvlS = getField(s, "lvl");
  if (state == "" || turbS == "" || chgS == "" || faultS == "" || lvlS == "") return;

  int turb = turbS.toInt(), chg = chgS.toInt(), fault = faultS.toInt();
  fishLvl = lvlS.toInt();

  // Rule: dirty water -> circulate (pump ON at 40+, OFF below 35)
  int want = lastPumpCmd;
  if (turb >= 40) want = 1;
  else if (turb < 35) want = 0;
  if (want < 0) want = 0;
  if (want != lastPumpCmd) { sendFish("CMD,FISH,PUMP," + String(want)); lastPumpCmd = want; }

  if (chg == 1 && lastChg != 1) Serial.println("ALERT,FISH,change the water");
  lastChg = chg;
  if (fault == 1 && lastFault != 1) Serial.println("ALERT,FISH,pump failure");
  lastFault = fault;
  if (state == "CRIT" && lastFishState != "CRIT") Serial.println("ALERT,FISH,critical");
  lastFishState = state;

  updateIrrigationBlock();
}

void handlePlant(const String &s) {
  String state = getField(s, "state");
  if (state == "") return;
  if (state == "CRIT" && lastPlantState != "CRIT") Serial.println("ALERT,PLANT,critical");
  lastPlantState = state;
}

// Rule: fan ON at 28 C and above, OFF below 26 C
void handleClim(const String &s) {
  String state = getField(s, "state"), tempS = getField(s, "temp");
  if (state == "" || tempS == "") return;
  float temp = tempS.toFloat();

  int want = lastFanCmd;
  if (temp >= 28) want = 1;
  else if (temp < 26) want = 0;
  if (want < 0) want = 0;
  if (want != lastFanCmd) { sendClim("CMD,CLIM,FAN," + String(want)); lastFanCmd = want; }

  if (state == "CRIT" && lastClimState != "CRIT") Serial.println("ALERT,CLIM,critical");
  lastClimState = state;
}

void readPort(Stream &port, String &buf, char zone) {
  while (port.available()) {
    char c = port.read();
    if (c == '\n') {
      buf.trim();
      if (buf.length() > 0) {
        Serial.println(buf);                 // forward every zone line
        if (zone == 'F' && buf.startsWith("FISH,"))  handleFish(buf);
        if (zone == 'P' && buf.startsWith("PLANT,")) handlePlant(buf);
        if (zone == 'C' && buf.startsWith("CLIM,"))  handleClim(buf);
      }
      buf = "";
    } else if (c != '\r' && buf.length() < 160) {
      buf += c;
    }
  }
}

// Lines from the PC: route SIM commands to the right zone
// HUBACK tells the PC "the hub received this and passed it to the zone".
void routePC(const String &s) {
  if (s.startsWith("SIM,FISH,"))       { Serial1.println(s); Serial.println("HUBACK,FISH"); }
  else if (s.startsWith("SIM,PLANT,")) { Serial2.println(s); Serial.println("HUBACK,PLANT"); }
  else if (s.startsWith("SIM,CLIM,"))  { Serial3.println(s); Serial.println("HUBACK,CLIM"); }
}

void readPC() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      linePC.trim();
      if (linePC.length() > 0) routePC(linePC);
      linePC = "";
    } else if (linePC.length() < 100) {
      linePC += c;
    }
  }
}

void setup() {
  Serial.begin(9600);
  Serial1.begin(9600);
  Serial2.begin(9600);
  Serial3.begin(9600);
  Serial.print("HUB,ready,v");
  Serial.println(HUB_VER);
}

void loop() {
  if (millis() - lastBeat >= 5000) {            // heartbeat: proves this firmware is loaded
    lastBeat = millis();
    Serial.print("HUB,alive,v");
    Serial.println(HUB_VER);
  }
  readPort(Serial1, lineF, 'F');
  readPort(Serial2, lineP, 'P');
  readPort(Serial3, lineC, 'C');
  readPC();
}
