// FISH zone (Arduino Uno) - compatible with the Mega hub and dashboard.py
// Extra: accepts "SIM,FISH,temp=30.5,lvl=60,..." from the PC control panel
//        (overrides the pots), "SIM,FISH,temp=auto" (that value back to its pot)
//        and "SIM,FISH,off" (everything back to the pots).
#include <Servo.h>

const int PIN_HEAT = 2, PIN_PUMP = 3;
const int PIN_GREEN = 4, PIN_YELLOW = 5, PIN_RED = 6;
const int PIN_FAULT = 7, PIN_BUZZ = 8, PIN_SERVO = 9;

Servo feeder;
bool heat = false;
bool heatOverride = false, heatCmd = false;
bool pumpCmd = false;
bool feeding = false;
bool hubActive = false;
unsigned long lastCmd = 0, feedStart = 0, lastSend = 0;
String line = "";

// ---- manual simulation from the PC control window ----
const char* SIM_KEYS[5] = {"temp", "lvl", "turb", "ph", "fault"};
bool  simOn[5]  = {false, false, false, false, false};
float simVal[5] = {0, 0, 0, 0, 0};

void handleSim(String c) {            // SIM,FISH,temp=30.5,lvl=60   or   SIM,FISH,off
  c = c.substring(9);
  String orig = c;
  if (c == "off") {
    for (int i = 0; i < 5; i++) simOn[i] = false;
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
    for (int i = 0; i < 5; i++) {
      if (k == SIM_KEYS[i]) {
        if (vs == "auto") simOn[i] = false;       // back to the pot / switch
        else { simOn[i] = true; simVal[i] = vs.toFloat(); }
      }
    }
  }
  Serial.print("ACK,FISH,");                   // tell the PC the command arrived
  Serial.println(orig);
}

int rangeState(float v, float okLo, float okHi, float warnLo, float warnHi) {
  if (v >= okLo && v <= okHi) return 0;
  if (v >= warnLo && v <= warnHi) return 1;
  return 2;
}

void handleCommand(String c) {
  c.trim();
  if (c.startsWith("SIM,FISH,")) { handleSim(c); return; }
  if (!c.startsWith("CMD,FISH,")) return;
  lastCmd = millis();
  hubActive = true;
  if (c.startsWith("CMD,FISH,PUMP,")) {
    pumpCmd = c.endsWith("1");
  } else if (c.startsWith("CMD,FISH,HEAT,")) {
    heatOverride = true;
    heatCmd = c.endsWith("1");
  } else if (c == "CMD,FISH,FEED") {
    feeding = true;
    feedStart = millis();
    feeder.write(90);
  }
}

void setup() {
  Serial.begin(9600);
  pinMode(PIN_HEAT, OUTPUT);
  pinMode(PIN_PUMP, OUTPUT);
  pinMode(PIN_GREEN, OUTPUT);
  pinMode(PIN_YELLOW, OUTPUT);
  pinMode(PIN_RED, OUTPUT);
  pinMode(PIN_BUZZ, OUTPUT);
  pinMode(PIN_FAULT, INPUT);          // needs a 10k pull-down to GND
  feeder.attach(PIN_SERVO);
  feeder.write(0);
}

void loop() {
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n' || ch == '\r') { handleCommand(line); line = ""; }
    else if (line.length() < 100) line += ch;
  }

  // le nourrisseur revient a 0 apres 1 seconde
  if (feeding && millis() - feedStart >= 1000) {
    feeder.write(0);
    feeding = false;
  }

  // sans commande pendant 5 s : l'override chauffage est annule.
  // La pompe garde sa derniere commande (le hub n'envoie que sur changement).
  if (hubActive && millis() - lastCmd > 5000) {
    hubActive = false;
    heatOverride = false;
  }

  if (millis() - lastSend < 1000) return;
  lastSend = millis();

  float temp = simOn[0] ? simVal[0] : 10 + analogRead(A0) / 1023.0 * 30.0;
  float lvl  = simOn[1] ? simVal[1] : analogRead(A1) / 1023.0 * 100.0;
  float turb = simOn[2] ? simVal[2] : analogRead(A2) / 1023.0 * 100.0;
  float ph   = simOn[3] ? simVal[3] : analogRead(A3) / 1023.0 * 14.0;
  bool fault = simOn[4] ? (simVal[4] > 0.5) : (digitalRead(PIN_FAULT) == HIGH);

  int sT = rangeState(temp, 24, 28, 20, 31);
  int sL = (lvl > 40) ? 0 : (lvl >= 20 ? 1 : 2);
  int sU = (turb < 40) ? 0 : (turb <= 70 ? 1 : 2);
  int sP = rangeState(ph, 6.5, 7.5, 6.0, 8.0);
  int worst = max(max(sT, sL), max(sU, sP));
  bool levelCrit = (sL == 2);
  if (fault) worst = 2;               // pump failure is always CRIT

  int chg = (turb > 70) ? 1 : 0;

  if (heatOverride) {
    heat = heatCmd;
  } else {
    if (temp < 24) heat = true;
    else if (temp >= 26) heat = false;
  }

  bool pumpOn = pumpCmd;

  // securites locales
  if (levelCrit) { heat = false; pumpOn = false; }
  if (fault) pumpOn = false;

  digitalWrite(PIN_HEAT, heat);
  analogWrite(PIN_PUMP, pumpOn ? 200 : 0);
  digitalWrite(PIN_GREEN,  worst == 0);
  digitalWrite(PIN_YELLOW, worst == 1);
  digitalWrite(PIN_RED,    worst == 2);
  digitalWrite(PIN_BUZZ, levelCrit);

  Serial.print("FISH,temp=");  Serial.print(temp, 1);
  Serial.print(",lvl=");       Serial.print((int)lvl);
  Serial.print(",turb=");      Serial.print((int)turb);
  Serial.print(",ph=");        Serial.print(ph, 1);
  Serial.print(",heat=");      Serial.print(heat ? 1 : 0);
  Serial.print(",pump=");      Serial.print(pumpOn ? 1 : 0);
  Serial.print(",fault=");     Serial.print(fault ? 1 : 0);
  Serial.print(",chg=");       Serial.print(chg);
  String simStr = "";                          // which values the PC is holding
  for (int i = 0; i < 5; i++) if (simOn[i]) { if (simStr.length()) simStr += "+"; simStr += SIM_KEYS[i]; }
  if (simStr.length()) { Serial.print(",sim="); Serial.print(simStr); }
  Serial.print(",state=");
  Serial.println(worst == 0 ? "OK" : (worst == 1 ? "WARN" : "CRIT"));
}