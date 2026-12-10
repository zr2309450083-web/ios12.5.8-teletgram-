"""Ensure the 0.2.3 recovery deb exists on device (upload + readback)."""
import hashlib
import importlib.util
import json
from pathlib import Path
from urllib.parse import quote

BASE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('filza_usb', BASE / 'filza-usb.py')
usb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usb)

LOCAL = BASE / 'telegram-update-fix-recovery_0.2.3_iphoneos-arm.deb'
REMOTE = '/var/mobile/Documents/Telegram-recovery-0.2.3.deb'
EXPECTED = 'B7E733253B8452C93075C3AD1EC331887EB8EC3D8BD4BD271F8F20E193D4F876'

data = LOCAL.read_bytes()
assert hashlib.sha256(data).hexdigest().upper() == EXPECTED, 'local recovery deb hash mismatch'

dev = usb.one_usb_device()
status, _, body = usb.request(dev, 'GET', quote(REMOTE))
out = {'before_status': status}
if status == 200 and body == data:
    out['upload'] = 'already present and identical'
else:
    status, headers, body = usb.request(
        dev, 'PUT', quote(REMOTE), body=data,
        headers={'Content-Type': 'application/vnd.debian.binary-package', 'If-None-Match': '*'})
    out['upload_status'] = status
    out['upload_response'] = body.decode('utf8', 'replace')[:300]
    if status not in (200, 201, 204):
        raise SystemExit(json.dumps(out, ensure_ascii=False))

status, _, body = usb.request(dev, 'GET', quote(REMOTE))
out.update({
    'after_status': status,
    'bytes': len(body),
    'sha256': hashlib.sha256(body).hexdigest().upper() if status == 200 else None,
    'identical': status == 200 and body == data,
})
print(json.dumps(out, ensure_ascii=False, indent=2))
