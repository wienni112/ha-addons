# OPC UA ↔ MQTT Bridge (Home Assistant Add-on)

High speed bidirectional OPC UA to MQTT bridge using OPC UA
Subscriptions.

This add-on connects to an OPC UA server (e.g. Siemens S7-1200 /
S7-1500) and synchronizes variables in real-time to MQTT.

No polling. No Node-RED. No HA discovery required.

------------------------------------------------------------------------

## 🚀 Features

-   OPC UA DataChange Subscriptions (low latency)
-   Bidirectional MQTT ↔ OPC UA
-   Configurable MQTT namespace
-   Fully configurable via Add-on options
-   Tags defined in YAML
-   Designed for industrial control (heating, automation, etc.)

------------------------------------------------------------------------

## 🏗 Architecture

OPC UA Server ⇄ HA Add-on (Subscriptions) ⇄ MQTT Broker

Topics structure:

`<prefix>`{=html}/state/`<path>`{=html} (SPS → MQTT)
`<prefix>`{=html}/cmd/`<path>`{=html} (MQTT → SPS)
`<prefix>`{=html}/meta/availability

Example:

opcua/plc01/state/Analog/Temp_Eingang
opcua/plc01/cmd/Sollwert/Temp_Halle opcua/plc01/meta/availability

------------------------------------------------------------------------

## ⚙ Add-on Configuration

### OPC UA

  Option                   Description
  ------------------------ ----------------------------------------------------
  url                      OPC UA endpoint (e.g. opc.tcp://192.168.1.10:4840)
  security                 None, Sign, SignAndEncrypt
  username                 Optional
  password                 Optional
  publishing_interval_ms   Subscription update rate

### MQTT

  Option          Description
  --------------- -----------------------
  host            MQTT broker host
  port            MQTT broker port
  topic_prefix    Base namespace
  qos_state       QoS for state updates
  qos_cmd         QoS for commands
  retain_states   Retain state messages

### Bridge

  Option      Description
  ----------- ------------------------
  tags_file   Path to tags YAML file

------------------------------------------------------------------------

## 📝 Tags Configuration

Create the file:

/config/opcua_mqtt_bridge/tags.yaml

Example:

read: - path: "Analog/Temp_Eingang" node: "ns=3;s=Analog.Temp_Eingang"
type: float

-   path: "Status/Heizung_Ausschank" node:
    "ns=3;s=Status.Heizung_Ausschank" type: bool

rw: - path: "Sollwert/Temp_Halle" node: "ns=3;s=Sollwert.Temp_Halle"
type: float

-   path: "Steuer/ANF/AUTO/JR" node: "ns=3;s=Steuer.ANF_AUTO_JR" type:
    bool

-   read = subscribe only

-   rw = subscribe + write support

------------------------------------------------------------------------

## 🔁 Write Logic

To write a value to the PLC:

`<prefix>`{=html}/cmd/`<path>`{=html}

Examples:

opcua/plc01/cmd/Sollwert/Temp_Halle → 22.5
opcua/plc01/cmd/Steuer/ANF/AUTO/JR → true

Supported values: - true / false - 1 / 0 - numeric values

------------------------------------------------------------------------

## 🟢 Availability

The bridge publishes:

`<prefix>`{=html}/meta/availability

Values: - online - offline

------------------------------------------------------------------------

## 🔐 Security

Currently supports: - None - Username/Password

Certificate-based security can be added in future versions.

------------------------------------------------------------------------

## 🧠 Notes

-   Uses OPC UA Subscriptions (not polling)
-   Designed for fast real-time sync
-   Thread-safe MQTT write handling
-   Suitable for heating and building automation systems

------------------------------------------------------------------------

## Recovery and watchdog (0.3.2)

MQTT retries automatically with a delay of 1–10 seconds, including when the broker
is unavailable at startup. Every successful connection restores the command
subscription, waits for SUBACK, replays the latest cached tag values, and updates
availability. Only the latest value per tag is cached; missed intermediate values
are not a history. Retained commands delivered on subscription are ignored.

Enable **Watchdog** on the Home Assistant add-on page. The Supervisor checks
`http://[HOST]:8099/health` inside the add-on network; no host port is exposed.
The check allows 120 seconds for startup or connection recovery. It then returns
HTTP 503 if MQTT QoS 1 heartbeats are not acknowledged or OPC UA probes stop
succeeding. A blocked asyncio loop also prevents the endpoint from responding.
The Supervisor determines the actual restart timing. A prolonged broker or SPS
outage can therefore cause repeated watchdog restarts until the dependency returns.

OPC UA is probed every 10 seconds with a 5-second request timeout. Unchanged tag
values alone never trigger a restart. The endpoint checks connectivity/progress;
it cannot prove the correctness of every individual OPC UA monitored item.

Stopping only Home Assistant Core leaves the bridge running while MQTT and the SPS
remain available. After a broker restart, the bridge restores MQTT operation
without requiring an add-on restart. Availability stays offline until OPC UA setup
and the MQTT command subscription have completed.

Tests (Python 3.11+): install `app/requirements.txt` and `tests/requirements.txt`,
then run `python -m unittest discover -s opcua_mqtt_bridge/tests -v` from the
repository root. Tests use local MQTT and OPC UA servers, not production devices.

## 🛠 Roadmap

-   OPC UA auto-browse generator
-   Certificate support
-   Deadband filtering
-   Change-only publishing
-   Write acknowledgment topics
-   HA MQTT Discovery mode (optional)

------------------------------------------------------------------------

## 👤 Maintainer

David Wieninger\
https://github.com/wienni112
