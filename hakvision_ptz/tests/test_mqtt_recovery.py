import asyncio
import importlib.util
from pathlib import Path
import socket
import sys
import threading
import unittest
from unittest.mock import Mock

from amqtt.broker import Broker
import paho.mqtt.client as mqtt

spec = importlib.util.spec_from_file_location('ptz_mqtt', Path(__file__).resolve().parents[1] / 'app/mqtt_client.py')
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)


async def until(predicate):
    async with asyncio.timeout(20):
        while not predicate():
            await asyncio.sleep(0.05)


def config(port=1883):
    return module.MqttConfig('127.0.0.1', port, '', '', 'ptz', 'test')


class Tests(unittest.IsolatedAsyncioTestCase):
    async def test_dns_failure_late_broker_and_restart(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        broker_cfg = {'listeners': {'default': {'type': 'tcp', 'bind': f'127.0.0.1:{port}'}},
                      'plugins': {'amqtt.plugins.authentication.AnonymousAuthPlugin': {'allow_anonymous': True}}}
        received = []
        subscriber = module.MqttSubscriber(config(port), lambda topic, data, ts: received.append(data))
        original = subscriber.client._create_socket_connection
        attempts = []

        def connect():
            attempts.append(True)
            if len(attempts) == 1:
                raise socket.gaierror(-5, 'Name has no usable address')
            return original()

        subscriber.client._create_socket_connection = connect
        worker = threading.Thread(target=subscriber.loop_forever, daemon=True)
        broker = None
        worker.start()
        try:
            await until(lambda: len(attempts) >= 2)
            self.assertTrue(worker.is_alive())
            self.assertFalse(subscriber.connected.is_set())
            broker = Broker(broker_cfg)
            await broker.start()
            await until(subscriber.connected.is_set)
            subscriber.publish('ptz/test/cmd/stop', '{}')
            await until(lambda: len(received) == 1)
            await broker.shutdown()
            broker = None
            await until(lambda: not subscriber.connected.is_set())
            self.assertTrue(worker.is_alive())
            broker = Broker(broker_cfg)
            await broker.start()
            await until(subscriber.connected.is_set)
            subscriber.publish('ptz/test/cmd/stop', '{"again": true}')
            await until(lambda: len(received) == 2)
            self.assertEqual(received[-1], {'again': True})
        finally:
            subscriber.client.disconnect()
            await asyncio.to_thread(worker.join, 3)
            if broker is not None:
                await broker.shutdown()
        self.assertFalse(worker.is_alive())

    async def test_rejections_and_retained_command(self):
        handler = Mock()
        subscriber = module.MqttSubscriber(config(), handler)
        client = Mock()
        subscriber._on_connect(client, None, None, Mock(is_failure=True))
        client.subscribe.assert_not_called()
        client.subscribe.return_value = (mqtt.MQTT_ERR_SUCCESS, 7)
        subscriber._on_connect(client, None, None, Mock(is_failure=False))
        self.assertFalse(subscriber.connected.is_set())
        subscriber._on_subscribe(client, None, 7, [Mock(is_failure=True)])
        self.assertFalse(subscriber.connected.is_set())
        subscriber._on_subscribe(client, None, 7, [Mock(is_failure=False)])
        self.assertTrue(subscriber.connected.is_set())
        subscriber._on_disconnect(client, None, Mock(), Mock(), None)
        self.assertFalse(subscriber.connected.is_set())
        subscriber._on_message(client, None, Mock(retain=True))
        handler.assert_not_called()


if __name__ == '__main__':
    unittest.main()
