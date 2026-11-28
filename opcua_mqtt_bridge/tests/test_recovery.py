import asyncio
import logging
import socket
import sys
import time
import unittest
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import paho.mqtt.client as mqtt
from amqtt.broker import Broker
from opcua_mqtt_bridge.mqtt_runtime import MqttRuntime
from opcua_mqtt_bridge.health import Health
from opcua_mqtt_bridge import bridge
from asyncua import Server, ua
import yaml


async def until(predicate, timeout=20):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.05)


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_bridge_writes_after_broker_restart(self):
        port = free_port()
        config = {'listeners': {'default': {'type': 'tcp', 'bind': f'127.0.0.1:{port}'}},
                  'plugins': {'amqtt.plugins.authentication.AnonymousAuthPlugin': {'allow_anonymous': True}}}
        broker = Broker(config)
        await broker.start()
        server = Server()
        await server.init()
        endpoint = f'opc.tcp://127.0.0.1:{free_port()}'
        server.set_endpoint(endpoint)
        index = await server.register_namespace('test')
        node = await server.nodes.objects.add_variable(index, 'value', ua.Variant(1, ua.VariantType.Int32))
        await node.set_writable()
        await server.start()
        sender = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        received = []
        loop = asyncio.get_running_loop()
        sender.on_connect = lambda c, u, f, rc, p: c.subscribe('test/full/#')
        sender.on_message = lambda c, u, m: loop.call_soon_threadsafe(received.append, (m.topic, m.payload))
        sender.connect_async('127.0.0.1', port)
        sender.reconnect_delay_set(1, 1)
        sender.loop_start()
        task = None
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tags = Path(tmp) / 'tags.yaml'
                tags.write_text(yaml.safe_dump({'rw': [{'path': 'value', 'node': node.nodeid.to_string(), 'type': 'int32'}]}))
                opts = {'mqtt': {'host': '127.0.0.1', 'port': port, 'topic_prefix': 'test/full'},
                        'opcua': {'url': endpoint}, 'bridge': {'tags_file': str(tags)}}
                await until(sender.is_connected)
                retained = sender.publish('test/full/value/set', '777', qos=1, retain=True)
                await until(retained.is_published)
                with patch.object(bridge, 'load_options', return_value=opts), patch.object(bridge, 'pki_paths', return_value={}):
                    task = asyncio.create_task(bridge.run_bridge_forever())
                    await until(lambda: ('test/full/meta/availability', b'online') in received)
                    self.assertEqual(await node.read_value(), 1)
                    sender.publish('test/full/value/set', '12', qos=1)
                    await until(lambda: ('test/full/value/status', b'ok') in received)
                    self.assertEqual(await node.read_value(), 12)
                    await broker.shutdown()
                    broker = None
                    await asyncio.sleep(0.3)
                    received.clear()
                    await node.write_value(ua.Variant(23, ua.VariantType.Int32))
                    broker = Broker(config)
                    await broker.start()
                    await until(lambda: ('test/full/meta/availability', b'online') in received)
                    await until(lambda: ('test/full/value', b'23') in received)
                    sender.publish('test/full/value/set', '99', qos=1)
                    await until(lambda: ('test/full/value/status', b'ok') in received)
                    self.assertEqual(await node.read_value(), 99)
                    await broker.shutdown()
                    broker = None
                    # Cancellation also closes subscriptions and both network loops.
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    task = None
        finally:
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            sender.disconnect()
            await asyncio.to_thread(sender.loop_stop)
            if broker is not None:
                await broker.shutdown()
            await server.stop()

    async def test_real_broker_restart_and_late_start(self):
        port = free_port()
        config = {'listeners': {'default': {'type': 'tcp', 'bind': f'127.0.0.1:{port}'}},
                  'plugins': {'amqtt.plugins.authentication.AnonymousAuthPlugin': {'allow_anonymous': True}}}
        broker = None
        opc = asyncio.Event()
        opc.set()
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        runtime = MqttRuntime(client, 'test/plc', 1, 0, True, opc, logging.getLogger('test'))
        messages = []
        loop = asyncio.get_running_loop()
        client.on_message = lambda c, u, m: loop.call_soon_threadsafe(messages.append, (m.topic, m.payload))
        runtime.publish_state('test/plc/value', '41')
        runtime.start({'host': '127.0.0.1', 'port': port})
        try:
            # MQTT may be down at add-on startup. The process must keep retrying.
            await asyncio.sleep(0.3)
            broker = Broker(config)
            await broker.start()
            await until(lambda: runtime.ready)
            await until(lambda: ('test/plc/value', b'41') in messages)
            client.publish('test/plc/value/set', '42', qos=1)
            await until(lambda: ('test/plc/value/set', b'42') in messages)
            await until(lambda: ('test/plc/meta/availability', b'online') in messages)
            runtime.heartbeat('before')
            await until(lambda: runtime.probe.is_published())
            runtime.heartbeat('acked')
            self.assertTrue(runtime.healthy())
            for value in ('43', '44'):
                await broker.shutdown()
                broker = None
                await until(lambda: not runtime.ready)
                messages.clear()
                runtime.publish_state('test/plc/value', value)
                broker = Broker(config)  # Empty retained store after restart.
                await broker.start()
                await until(lambda: runtime.ready)
                await until(lambda: ('test/plc/value', value.encode()) in messages)
                await until(lambda: ('test/plc/meta/availability', b'online') in messages)
                client.publish('test/plc/value/set', value, qos=1)
                await until(lambda: ('test/plc/value/set', value.encode()) in messages)
        finally:
            client.disconnect()
            await asyncio.to_thread(client.loop_stop)
            if broker is not None:
                await broker.shutdown()

    async def test_watchdog_grace_ack_timeout_and_http(self):
        client = Mock()
        opc = asyncio.Event()
        runtime = MqttRuntime(client, 'test', 1, 0, True, opc, logging.getLogger('test'))
        health = Health(runtime)
        server = await asyncio.start_server(health.handle, '127.0.0.1', 0)
        port = server.sockets[0].getsockname()[1]

        async def request():
            reader, writer = await asyncio.open_connection('127.0.0.1', port)
            writer.write(b'GET /health HTTP/1.1\r\nHost: localhost\r\n\r\n')
            await writer.drain()
            response = await reader.read()
            writer.close()
            await writer.wait_closed()
            return response

        try:
            self.assertIn(b'200 OK', await request())
            runtime.last_ok = time.monotonic() - 121
            self.assertIn(b'503 Service Unavailable', await request())
            runtime.ready = True
            client.is_connected.return_value = True
            runtime.probe = Mock()
            runtime.probe.is_published.return_value = False
            runtime.heartbeat('stuck')
            self.assertFalse(runtime.healthy())
            runtime.probe.is_published.return_value = True
            runtime.heartbeat('recovered')
            self.assertIn(b'200 OK', await request())
            health.opc_last_ok = time.monotonic() - 121
            self.assertIn(b'503 Service Unavailable', await request())
            health.opc_ok()
            self.assertIn(b'200 OK', await request())
        finally:
            server.close()
            await server.wait_closed()

    async def test_rejected_connections_and_subscriptions_stay_unready(self):
        client = Mock()
        client.subscribe.return_value = (mqtt.MQTT_ERR_SUCCESS, 7)
        runtime = MqttRuntime(client, 'test', 1, 0, True, asyncio.Event(), logging.getLogger('test'))
        runtime._connected(135)
        client.subscribe.assert_not_called()
        runtime._connected(0)
        runtime._subscribed(7, [Mock(is_failure=True)])
        self.assertFalse(runtime.ready)
        runtime._subscribed(8, [Mock(is_failure=False)])
        self.assertFalse(runtime.ready)


if __name__ == '__main__':
    unittest.main()
