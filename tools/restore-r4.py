"""Restore the r4 dylib (known to load) now that AntiTGUpdate is removed."""
import hashlib
import importlib.util
import json
from pathlib import Path
from urllib.parse import quote

BASE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('filza_usb', BASE / 'filza-usb.py')
usb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usb)

R4_SHA = '9E207A93EF814C373AEFD6F15B3E03F093519F015B448559B426988EDF6CAAC1'
data = (BASE / 'TGUpdateFix12-r4.dylib').read_bytes()
assert hashlib.sha256(data).hexdigest().upper() == R4_SHA

dev = usb.one_usb_device()
out = {}
for d in ['/usr/lib/TweakInject', '/Library/MobileSubstrate/DynamicLibraries']:
    t = f'{d}/TGUpdateFix12.dylib'
    st, _, _ = usb.request(dev, 'PUT', quote(t), body=data,
                           headers={'Content-Type': 'application/octet-stream'})
    st2, _, back = usb.request(dev, 'GET', quote(t))
    out[t] = {'put': st, 'get': st2, 'bytes': len(back),
              'sha256': hashlib.sha256(back).hexdigest().upper() if st2 == 200 else None,
              'ok': st2 == 200 and back == data}
for p in ['AntiTGUpdate.dylib', 'AntiTGUpdate.plist']:
    st, _, b = usb.request(dev, 'GET', quote(f'/usr/lib/TweakInject/{p}'))
    out[f'/usr/lib/TweakInject/{p}'] = {'status': st}
print(json.dumps(out, ensure_ascii=True, indent=2))
