# Changelog

## 0.2.8

- Retry MQTT DNS/network failures during startup instead of exiting.
- Reconnect with 1–10 second backoff and restore command subscriptions.
- Fix Paho v2 disconnect callback and reject failed connections/subscriptions.
- Mark online only after command subscription acknowledgement.
- Ignore retained PTZ commands delivered when subscribing.
- Set an explicit base image for current Supervisor builds.
