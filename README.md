# Smart Aquaponic Greenhouse (Serre Aquaponique Intelligente)

An automated, simulated IoT aquaponic ecosystem that links aquatic life, plant cultivation, and climate control across a multi-microcontroller network. Built and tested using **SimulIDE**, **Arduino firmwares**, and a **Python web-based supervision dashboard**.

\--- ## 🖼️ Screenshots &amp; Interfaces ### Real-Time Web Supervision Dashboard ![Web Dashboard](screenshots/Screenshot%202026-12-28%20164400.png) \*Monitors real-time telemetry across aquatic, botanical, and atmospheric zones with automatic sensor tracking.\* ### Control Panel &amp; Scenario Simulator ![Control Panel](screenshots/Screenshot%202026-12-28%20164427.png) \*Manual control panel with 10 pre-configured failure and stress-testing scenarios.\* ---

---

## 📌 System Architecture

The project employs a **3-tier hierarchical architecture** balancing local hardware safety with central rule enforcement and remote monitoring:

```text
 [ TIER 3: REMOTE SUPERVISION & CONTROL ]
 ├── Python Web Dashboard (dashboard.py - http://localhost:8000)
 └── Python Scenario Simulator (control_panel.py)
                         │ (SerialLoom Virtual Serial: COM10 ↔ COM11)
                         ▼
 [ TIER 2: CENTRAL HUB COORDINATION ]
 └── Arduino Mega 2560 (hub_mega)
     ├── Hardware Serial1 ──> Fish Zone (Arduino Uno)
     ├── Hardware Serial2 ──> Plant Zone (Arduino Uno)
     └── Hardware Serial3 ──> Climate Zone (Arduino Nano)
                         ▼
 [ TIER 1: LOCAL SAFETY & SENSING (SimulIDE 1.1.0-SR2) ]
 ├── Fish Zone (Arduino Uno): Water Temp, Water Level, Turbidity, pH -> Heater, Filter Pump, Buzzer
 ├── Plant Zone (Arduino Uno): Soil Moisture, Soil pH, Light Level -> Irrigation Pump, Cultivation Lamp PWM
 └── Climate Zone (Arduino Nano): DHT22 Air Temp/Humidity -> Ventilation Fan, Servo Window (0° to 90°)
```

---

## ⚡ Key Inter-Zone Safety Rules

1. **Fish Tank Protection Rule**: If fish tank water level falls below **20%**, the central Arduino Mega hub forcefully blocks plant irrigation to prevent emptying the tank and burning out the pump.
2. **Water Quality & Filtration**: When water turbidity reaches **40**, the filtration pump engages. If turbidity exceeds **70**, the system issues a critical `Change the water` alert.
3. **Automated Climate Regulation**: When air temperature reaches **28 °C**, the window servo actuates to 90° and the cooling fan starts automatically.
4. **Soil Moisture Control**: Soil moisture below **30%** triggers irrigation up to **45%**, provided the fish tank water level is safe (>20%).

---

## 🧪 10 Pre-Configured Test Scenarios

The system includes 10 preset scenarios triggerable via `control_panel.py`:

1. **All Normal**: All parameters maintained within nominal boundaries.
2. **Dirty Water**: Turbidity set to 60; activates fish tank filtration pump.
3. **Change the Water**: Turbidity set to 85; triggers critical replacement alert.
4. **Tank Low**: Water level drops to 12%; triggers fish zone safety and locks plant irrigation.
5. **Pump Failure**: Simulates mechanical pump fault; triggers CRIT state and audio buzzer.
6. **Cold Water**: Water temperature drops to 18 °C; engages heating resistor.
7. **Dry Soil**: Soil moisture drops to 20%; engages irrigation pump.
8. **Dark Greenhouse**: Ambient light drops to 10%; activates dimmable growth lamp.
9. **Hot Day**: Air temperature rises to 29 °C; opens window servo and starts fan.
10. **Heat Wave**: Air temperature reaches 34 °C; triggers critical climate alarm.

---

## 🚀 Getting Started

### Prerequisites
- **SimulIDE** (v1.1.0-SR2)
- **Virtual Serial Port Bridge** (e.g., SerialLoom pairing `COM10` ↔ `COM11`)
- **Python 3.x** (`pyserial`, `flask` or standard library dependencies)

### Setup & Run Sequence
1. **Bridge Serial Ports**: Create a virtual pair connecting `COM10` and `COM11` at 9600 baud.
2. **Launch SimulIDE**:
   - Open the `.simu` circuit schematic.
   - Load pre-compiled `.hex` firmwares into the Fish (Uno), Plant (Uno), Climate (Nano), and Hub (Mega) boards.
   - Connect the Mega Hub's `Serial` to `COM10` and press **Start**.
3. **Run Web Dashboard**:
   ```bash
   python python/dashboard.py --port COM11
   ```
   Open `http://localhost:8000` in your web browser.
4. **Run Scenario Control Panel**:
   ```bash
   python python/control_panel.py
   ```

---

## 📁 Repository Directory Structure

```text
.
├── arduino/
│   ├── zone_fish/        # Fish zone Arduino Uno firmware
│   ├── zone_plants/      # Plant zone Arduino Uno firmware
│   ├── zone_climate/     # Climate zone Arduino Nano firmware
│   └── hub_mega/         # Central Mega 2560 routing firmware
├── simulide/
│   ├── circuit.simu      # Main SimulIDE schematic
│   └── hex/              # Pre-compiled firmware binaries
├── python/
│   ├── dashboard.py      # Real-time web server & dashboard
│   ├── control_panel.py  # Scenario simulator GUI
│   └── requirements.txt  # Python requirements
├── docs/
│   └── architecture.png  # IoT system architecture diagram
├── .gitignore            # Git exclusion rules
├── LICENSE               # MIT License
└── README.md             # Project documentation
```
