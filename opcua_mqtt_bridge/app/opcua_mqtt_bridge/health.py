"""Supervisor health endpoint; no host port needs to be exposed."""
import asyncio
import time


class Health:
    def __init__(self, mqtt_runtime):
        self.mqtt = mqtt_runtime
        self.opc_last_ok = time.monotonic()

    def opc_ok(self):
        self.opc_last_ok = time.monotonic()

    def healthy(self):
        return self.mqtt.healthy() and time.monotonic() - self.opc_last_ok < 120

    async def handle(self, reader, writer):
        try:
            request = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 5)
            if request.split(b'\r\n', 1)[0] not in (b'GET /health HTTP/1.1', b'GET /health HTTP/1.0'):
                status, body = '404 Not Found', b'not found\n'
            elif self.healthy():
                status, body = '200 OK', b'ok\n'
            else:
                status, body = '503 Service Unavailable', b'connection progress timed out\n'
            writer.write(f'HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n'.encode() + body)
            await writer.drain()
        except (TimeoutError, ConnectionError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            writer.close()
            await writer.wait_closed()
