// PLANT zone (Arduino Uno) - compatible with the Mega hub and dashboard.py
// Extra: accepts "SIM,PLANT,soil=20,ph=6.5,light=40" from the PC control panel
//        ("soil" sets the simulated soil moisture once, then it keeps drying /
//        getting watered; "ph" and "light" override the pots), "ph=auto" /
//        "light=auto" (back to the pot) and "SIM,PLANT,off".
const int PIN_SOIL  = A0;
const int PIN_PH    = A1;
const int PIN_LIGHT = A2;

const int PIN_PUMP   = 3;
const int PIN_LAMP   = 5;
const int LED_GREEN  = 6;
const int LED_YELLOW = 7;
const int LED_RED    = 8;

bool pumpOn = false;

// Override du hub (expire apres 5 s sans commande)
bool cmdPumpActive = false;
bool cmdPumpValue  = false;
bool cmdLampActive = false;
int  cmdLampValue  = 0;
unsigned long lastPumpCmdMs = 0;
unsigned long lastLampCmdMs = 0;

String rxLine = "";
unsigned long lastSend = 0;
unsigned long lastSim  = 0;

// Humidite du sol simulee (part du potentiometre, seche, s'arrose)
float soilSim = -1;     // -1 = pas initialise
int   lastPot = -1;
bool  pumpFinal = false;

// ---- manual simulation from the PC control window ----
bool  simPh = false, simLight = false;
float vPh = 7.0, vLight = 50;

void handleSim(String c) {            // SIM,PLANT,soil=20,ph=6.5   or   SIM,PLANT,off
  c = c.substring(10);
  String orig = c;
  if (c == "off") {
    simPh = false; simLight = false;
    c = "";                                    // nothing left to parse
  }
  while (c.length() > 0) {
    int comma = c.indexOf(',');
    String pair = (comma < 0) ? c : c.substring(0, comma);
    c = (comma < 0) ? "" : c.substring(comma + 1);
    int eq = pair.indexOf('=');
    if (eq < 1) continue;
    String k = pair.substring(0, eq);
    String vs = pair.substring(eq + 1);
    float v = vs.toFloat();
    bool autoV = (vs == "auto");
    if (k == "soil" && !autoV) { soilSim = constrain(v, 0, 100); }   // one-shot
    if (k == "ph")    { simPh = !autoV;    if (!autoV) vPh = v; }
    if (k == "light") { simLight = !autoV; if (!autoV) vLight = v; }
  }
  Serial.print("ACK,PLANT,");                  // tell the PC the command arrived
  Serial.println(orig);
}

// 0 = OK, 1 = WARN, 2 = CRIT
int stateSoil(int s) {
  if (s < 20 || s > 90) return 2;
  if (s < 30 || s > 80) return 1;
  return 0;
}
int statePh(float p) {
  if (p < 5.5 || p > 7.5) return 2;
  if (p < 6.0 || p > 7.0) return 1;
  return 0;
}
int stateLight(int l) {
  if (l < 15) return 2;
  if (l < 30) return 1;
  return 0;
}

void handleCommand(String line) {
  line.trim();
  if (line.startsWith("SIM,PLANT,")) { handleSim(line); return; }
  if (!line.startsWith("CMD,PLANT,")) return;
  String rest = line.substring(10);
  int comma = rest.indexOf(',');
  String action = (comma < 0) ? rest : rest.substring(0, comma);
  int value = (comma < 0) ? 0 : rest.substring(comma + 1).toInt();

  if (action == "PUMP") {
    cmdPumpActive = true;
    cmdPumpValue  = (value == 1);
    lastPumpCmdMs = millis();
  } else if (action == "ALLOW") {            // ancien hub: 0 = bloquer, 1 = liberer
    if (value == 0) {
      cmdPumpActive = true;
      cmdPumpValue  = false;
      lastPumpCmdMs = millis();
    } else {
      cmdPumpActive = false;
    }
  } else if (action == "LAMP") {
    cmdLampActive = true;
    cmdLampValue  = constrain(value, 0, 100);
    lastLampCmdMs = millis();
  }
}

void readSerial() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      if (rxLine.length() > 0) handleCommand(rxLine);
      rxLine = "";
    } else if (rxLine.length() < 100) {
      rxLine += c;
    }
  }
}

void setup() {
  Serial.begin(9600);
  pinMode(PIN_PUMP, OUTPUT);
  pinMode(PIN_LAMP, OUTPUT);
  pinMode(LED_GREEN, OUTPUT);
  pinMode(LED_YELLOW, OUTPUT);
  pinMode(LED_RED, OUTPUT);

  // test au demarrage: les 3 LED clignotent 0,5 s
  digitalWrite(LED_GREEN, HIGH);
  digitalWrite(LED_YELLOW, HIGH);
  digitalWrite(LED_RED, HIGH);
  delay(500);
  digitalWrite(LED_GREEN, LOW);
  digitalWrite(LED_YELLOW, LOW);
  digitalWrite(LED_RED, LOW);
}

void loop() {
  readSerial();

  if (cmdPumpActive && millis() - lastPumpCmdMs > 5000) cmdPumpActive = false;
  if (cmdLampActive && millis() - lastLampCmdMs > 5000) cmdLampActive = false;

  int pot   = map(analogRead(PIN_SOIL), 0, 1023, 0, 100);
  int light = simLight ? (int)vLight : map(analogRead(PIN_LIGHT), 0, 1023, 0, 100);
  float ph  = simPh ? vPh : analogRead(PIN_PH) * 14.0 / 1023.0;

  // Si le pot bouge de plus de 5 %, on repart de sa valeur
  if (soilSim < 0 || abs(pot - lastPot) > 5) {
    soilSim = pot;
    lastPot = pot;
  }

  // Chaque seconde: seche de 1 %, ou +3 % si la pompe tourne
  if (millis() - lastSim >= 1000) {
    lastSim = millis();
    if (pumpFinal) soilSim += 3.0;
    else           soilSim -= 1.0;
    soilSim = constrain(soilSim, 0, 100);
    lastPot = pot;
  }

  int soil = (int)soilSim;

  // Pompe: hysteresis locale, le hub peut forcer
  if (soil < 30) pumpOn = true;
  else if (soil > 45) pumpOn = false;
  pumpFinal = cmdPumpActive ? cmdPumpValue : pumpOn;
  if (soil > 90) pumpFinal = false;          // securite locale prioritaire
  digitalWrite(PIN_PUMP, pumpFinal ? HIGH : LOW);

  // Lampe
  int lamp = 0;
  if (light < 30) lamp = map(light, 0, 30, 100, 20);
  if (cmdLampActive) lamp = cmdLampValue;
  analogWrite(PIN_LAMP, map(lamp, 0, 100, 0, 255));

  int st = max(stateSoil(soil), max(statePh(ph), stateLight(light)));
  digitalWrite(LED_GREEN,  st == 0);
  digitalWrite(LED_YELLOW, st == 1);
  digitalWrite(LED_RED,    st == 2);

  if (millis() - lastSend >= 1000) {
    lastSend = millis();
    Serial.print("PLANT,soil=");  Serial.print(soil);
    Serial.print(",ph=");         Serial.print(ph, 1);
    Serial.print(",light=");      Serial.print(light);
    Serial.print(",pump=");       Serial.print(pumpFinal ? 1 : 0);
    Serial.print(",lamp=");       Serial.print(lamp);
    if (simPh || simLight) {                   // which values the PC is holding
      Serial.print(",sim=");
      if (simPh) Serial.print("ph");
      if (simPh && simLight) Serial.print("+");
      if (simLight) Serial.print("light");
    }
    Serial.print(",state=");
    Serial.println(st == 0 ? "OK" : (st == 1 ? "WARN" : "CRIT"));
  }
}