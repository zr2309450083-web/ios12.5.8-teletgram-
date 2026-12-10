"""Create the AntiTGUpdate disable marker in the live container and verify it."""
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
out = {}
for target in [f'{DOCS}/AntiTGUpdate.disabled', '/var/mobile/Documents/AntiTGUpdate.disabled']:
    st, _, _ = usb.request(dev, 'PUT', quote(target), body=b'disabled by local repair\n',
                           headers={'Content-Type': 'text/plain'})
    st2, headers, body = usb.request(dev, 'GET', quote(target))
    out[target] = {'put': st, 'get': st2, 'bytes': len(body)}

# confirm our r4 library is still in place while we test the original plugin hypothesis
for p in ['/usr/lib/TweakInject/TGUpdateFix12.dylib', '/usr/lib/TweakInject/TGUpdateFix12.plist']:
    st, _, body = usb.request(dev, 'GET', quote(p))
    out[p] = {'status': st, 'bytes': len(body)}

print(json.dumps(out, ensure_ascii=True, indent=2))
