"""Verify r4 deb presence on device + peek at current logs in the live container."""
import hashlib
import importlib.util
import json
from pathlib import Path
from urllib.parse import quote

BASE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('filza_usb', BASE / 'filza-usb.py')
usb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usb)

CONTAINER = 'F622F0AD-DFF3-4EDF-9B9B-6C58DCAEEB2D'
DOCS = f'/private/var/mobile/Containers/Data/Application/{CONTAINER}/Documents'
EXPECTED = '4FC2AD57A74E84CD20135280C4721C8D3F8B46E41AED942A72AF696296C0AD91'

out = {}
dev = usb.one_usb_device()
out['device_id'] = dev

# 1) r4 deb on device
status, headers, body = usb.request(dev, 'GET', quote('/var/mobile/Documents/Telegram-r4-0.2.4.deb'))
out['r4_deb'] = {
    'status': status,
    'bytes': len(body),
    'sha256': hashlib.sha256(body).hexdigest().upper() if status == 200 else None,
    'matches_expected': status == 200 and hashlib.sha256(body).hexdigest().upper() == EXPECTED,
}
local = BASE / 'telegram-update-fix-ios12_0.2.4_iphoneos-arm.deb'
out['r4_deb']['matches_local'] = status == 200 and body == local.read_bytes()

# 2) recovery deb on device
status, _, body = usb.request(dev, 'GET', quote('/var/mobile/Documents/Telegram-recovery-0.2.3.deb'))
out['recovery_deb'] = {'status': status, 'bytes': len(body)}

# 3) current log world in live container
for name in ['TGUpdateFix-v2.log', 'TGUpdateFix-v1.log', 'UIProbe.log', 'AntiTGUpdate.log', 'AntiTGUpdate.disabled']:
    status, headers, body = usb.request(dev, 'GET', quote(f'{DOCS}/{name}'))
    out[name] = {
        'status': status,
        'bytes': len(body),
        'last_modified': headers.get('Last-Modified'),
        'text': body.decode('utf8', 'replace')[-3000:] if status == 200 and body else None,
    }

print(json.dumps(out, ensure_ascii=False, indent=2))
