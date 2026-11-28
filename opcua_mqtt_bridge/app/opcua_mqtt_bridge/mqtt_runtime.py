"""MQTT recovery. Application state is confined to the asyncio thread."""
import asyncio
import time

import paho.mqtt.client as mqtt


class MqttRuntime:
    def __init__(self, client, prefix, qos_cmd, qos_state, retain, opc_online, log):
        self.client = client
        self.prefix = prefix
        self.qos_cmd = qos_cmd
        self.qos_state = qos_state
        self.retain = retain
        self.opc_online = opc_online
        self.log = log
        self.loop = asyncio.get_running_loop()
        self.ready = False
        self.subscription_mid = None
        self.states = {}
        self.last_ok = time.monotonic()
        self.probe = None
        client.on_connect = lambda c, u, f, rc, p: self.loop.call_soon_threadsafe(self._connected, int(rc.value))
        client.on_disconnect = lambda c, u, f, rc, p: self.loop.call_soon_threadsafe(self._disconnected)
        client.on_subscribe = lambda c, u, mid, codes, p: self.loop.call_soon_threadsafe(self._subscribed, mid, codes)

    def start(self, cfg):
        self.client.reconnect_delay_set(min_delay=1, max_delay=10)
        self.client.max_queued_messages_set(1000)
        self.client.connect_async(cfg['host'], int(cfg['port']), keepalive=30)
        self.client.loop_start()

    def _disconnected(self):
        self.ready = False
        self.subscription_mid = None
        self.probe = None
        self.log.warning('MQTT disconnected; automatic reconnect active')

    def _connected(self, rc):
        self.ready = False
        self.subscription_mid = None
        self.probe = None
        if rc != 0:
            self.log.error('MQTT connection rejected: %s', rc)
            return
        result, mid = self.client.subscribe(self.prefix + '/#', qos=self.qos_cmd)
        if result == mqtt.MQTT_ERR_SUCCESS:
            self.subscription_mid = mid
        self.log.info('MQTT connected; restoring command subscription')

    def _subscribed(self, mid, codes):
        if mid != self.subscription_mid:
            return
        if not codes or any(code.is_failure for code in codes):
            self.log.error('MQTT command subscription rejected: %s', codes)
            return
        self.ready = True
        for topic, payload in self.states.items():
            self.client.publish(topic, payload, qos=self.qos_state, retain=self.retain)
        self.publish_availability()
        self.log.info('MQTT subscription restored; replayed %d states', len(self.states))

    def publish_availability(self):
        if self.ready:
            self.client.publish(self.prefix + '/meta/availability',
                                'online' if self.opc_online.is_set() else 'offline', qos=1, retain=True)

    def publish_state(self, topic, payload):
        # Keep only the latest value per tag during a broker outage.
        self.states[topic] = payload
        if self.ready:
            return self.client.publish(topic, payload, qos=self.qos_state, retain=self.retain)

    def heartbeat(self, timestamp):
        if not self.ready or not self.client.is_connected():
            return
        if self.probe is not None:
            if not self.probe.is_published():
                return
            self.last_ok = time.monotonic()
        self.probe = self.client.publish(self.prefix + '/meta/heartbeat_ts', timestamp, qos=1, retain=True)
        self.client.publish(self.prefix + '/meta/bridge_state',
                            'running' if self.opc_online.is_set() else 'opc_offline', qos=1, retain=True)

    def healthy(self):
        return time.monotonic() - self.last_ok < 120
