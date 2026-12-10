"""Transfer the prepared test package to Filza over existing USB, without pairing secrets."""
from pathlib import Path
import argparse
import hashlib
import http.client
import json
import plistlib
import socket
import struct
import sys
from urllib.parse import quote

SERVICE = ('127.0.0.1', 27015)
PHONE_PORT = 11111
PACKAGE = Path(__file__).resolve().parent / 'anti-telegram-update_0.1.0-test1_iphoneos-arm.deb'
EXPECTED_HASH = 'B85985A295E5726F49C2944797C3951BEEE51FDD958CEF903961849B3877383C'
REMOTE = '/var/mobile/Documents/Telegram-update-test.deb'


def exact(sock, length):
    data = b''
    while len(data) < length:
        chunk = sock.recv(length - len(data))
        if not chunk:
            raise ConnectionError('USB service closed the connection')
        data += chunk
    return data


def mux(sock, request):
    body = plistlib.dumps(dict(ClientVersionString='filza-file-transfer', ProgName='filza-file-transfer', kLibUSBMuxVersion=3, **request))
    sock.sendall(struct.pack('<IIII', 16 + len(body), 1, 8, 1) + body)
    length, _, _, _ = struct.unpack('<IIII', exact(sock, 16))
    if not 16 <= length <= 8 * 1024 * 1024:
        raise ValueError('Invalid USB service response length')
    return plistlib.loads(exact(sock, length - 16))


def one_usb_device():
    with socket.create_connection(SERVICE, timeout=5) as sock:
        devices = [d for d in mux(sock, {'MessageType': 'ListDevices'}).get('DeviceList', []) if d.get('Properties', {}).get('ConnectionType') == 'USB']
    if len(devices) != 1:
        raise RuntimeError(f'Expected one connected USB iPhone, got {len(devices)}')
    return devices[0]['DeviceID']


class UsbHttpConnection(http.client.HTTPConnection):
    def __init__(self, device_id):
        super().__init__('localhost', PHONE_PORT, timeout=10)
        self.device_id = device_id

    def connect(self):
        sock = socket.create_connection(SERVICE, timeout=5)
        try:
            result = mux(sock, {'MessageType': 'Connect', 'DeviceID': self.device_id, 'PortNumber': socket.htons(PHONE_PORT)})
            if result.get('Number') != 0:
                raise ConnectionError(f'Filza USB port is not available: {result.get("Number")}')
            sock.settimeout(10)
            self.sock = sock
        except Exception:
            sock.close()
            raise


def request(device_id, method, target, body=None, headers=None):
    conn = UsbHttpConnection(device_id)
    try:
        conn.request(method, target, body=body, headers={'Connection': 'close', 'User-Agent': 'Filza-USB-local-transfer', **(headers or {})})
        response = conn.getresponse()
        payload = response.read(2 * 1024 * 1024)
        return response.status, dict(response.getheaders()), payload
    finally:
        conn.close()


def emit(value):
    print(json.dumps(value, ensure_ascii=False))


def inspect(device_id):
    for path in ['/scripts/filemanager.js', '/var/mobile/Documents/']:
        if path.endswith('.js'):
            status, headers, body = request(device_id, 'GET', path)
        else:
            status, headers, body = request(device_id, 'PROPFIND', path, headers={'Depth': '0'})
        emit({'method': 'GET' if path.endswith('.js') else 'PROPFIND', 'path': path, 'status': status, 'content_type': headers.get('Content-Type'), 'body': body.decode('utf8', 'replace')})


def transfer(device_id):
    local = PACKAGE.read_bytes()
    assert hashlib.sha256(local).hexdigest().upper() == EXPECTED_HASH, 'Local package hash differs from the validated package'
    parent = '/var/mobile/Documents/'
    status, _, body = request(device_id, 'PROPFIND', parent, headers={'Depth': '0'})
    if status != 207:
        raise RuntimeError(f'Phone Documents folder was not confirmed: {status}: {body[:200]!r}')
    status, _, existing = request(device_id, 'GET', quote(REMOTE))
    if status == 200:
        if existing != local:
            raise RuntimeError('A different file already exists at the target path; refusing to overwrite it')
        emit({'upload': 'already present and identical', 'remote_path': REMOTE})
    elif status == 404:
        status, _, response = request(device_id, 'PUT', quote(REMOTE), body=local, headers={'Content-Type': 'application/vnd.debian.binary-package', 'If-None-Match': '*'})
        emit({'upload_status': status, 'remote_path': REMOTE, 'response': response.decode('utf8', 'replace')[:1000]})
        if status not in (200, 201, 204):
            raise RuntimeError('Upload did not report success')
    else:
        raise RuntimeError(f'Unexpected target check result: {status}')
    status, _, received = request(device_id, 'GET', quote(REMOTE))
    assert status == 200 and received == local, 'Read-back verification failed'
    emit({'verified': True, 'transport': 'USB -> existing Filza WebDAV service', 'remote_path': REMOTE, 'bytes': len(received), 'sha256': hashlib.sha256(received).hexdigest().upper(), 'installed': False})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['inspect', 'transfer'])
    args = parser.parse_args()
    device_id = one_usb_device()
    {'inspect': inspect, 'transfer': transfer}[args.action](device_id)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        emit({'error': str(error)})
        sys.exit(1)
