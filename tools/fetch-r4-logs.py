"""Pull r4/v2 log + related logs from the live container."""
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
dev = usb.one_usb_device()
out = {'device_id': dev, 'fetched_at_note': 'last_modified is device clock (UTC)'}
for name in ['TGUpdateFix-v2.log', 'TGUpdateFix-v1.log', 'UIProbe.log', 'AntiTGUpdate.log']:
    st, headers, body = usb.request(dev, 'GET', quote(f'{DOCS}/{name}'))
    entry = {'status': st, 'bytes': len(body), 'last_modified': headers.get('Last-Modified')}
    if st == 200:
        (BASE / name).write_bytes(body)
        entry['tail'] = body.decode('utf8', 'replace')[-4000:]
    out[name] = entry

# our installed files still present?
for p in ['/usr/lib/TweakInject/TGUpdateFix12.dylib',
          '/Library/MobileSubstrate/DynamicLibraries/TGUpdateFix12.dylib']:
    st, _, body = usb.request(dev, 'GET', quote(p))
    out[p] = {'status': st, 'bytes': len(body)}

print(json.dumps(out, ensure_ascii=True, indent=2))
