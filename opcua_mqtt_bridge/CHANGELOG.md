# Changelog

## 0.3.2

- Restore command subscriptions after every MQTT connection, including broker updates.
- Keep retrying if MQTT is unavailable at startup.
- Replay the latest known value of each tag after reconnect, including unchanged values.
- Restore availability after command subscription acknowledgement.
- Add a Supervisor HTTP watchdog with a 120-second startup/recovery grace period.
- Check MQTT QoS 1 acknowledgements and actively probe OPC UA every 10 seconds.
- Bound OPC UA cleanup operations and close network resources on shutdown.
