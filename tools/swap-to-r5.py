"""Swap r4 -> r5 (animated dismiss + state repair) and pull AntiTGUpdate out of the
tweak directories so the next launch isolates a single variable. All reversible."""
import hashlib
import importlib.util
import json
from pathlib import Path
from urllib.parse import quote

BASE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('filza_usb', BASE / 'filza-usb.py')
usb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usb)

DYLIB = BASE / 'TGUpdateFix12-r5.dylib'
R5_SHA = '06C8591D01D8FDAC37091D5B6FE6B6A05BD83D2F04CB2E0977E95449C66F39A5'
data = DYLIB.read_bytes()
assert hashlib.sha256(data).hexdigest().upper() == R5_SHA, 'r5 dylib hash mismatch'

PLIST = (BASE / 'TGUpdateFix12-r5.plist')
if not PLIST.exists():
    PLIST.write_bytes(('<?xml version="1.0" encoding="UTF-8"?>\n'
                       '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                       '<plist version="1.0">\n<dict>\n\t<key>Filter</key>\n\t<dict>\n'
                       '\t\t<key>Bundles</key>\n\t\t<array>\n\t\t\t<string>ph.telegra.Telegraph</string>\n'
                       '\t\t</array>\n\t</dict>\n</dict>\n</plist>\n').encode())

DIRS = ['/usr/lib/TweakInject', '/Library/MobileSubstrate/DynamicLibraries']
dev = usb.one_usb_device()
out = {'device_id': dev, 'r5_placement': {}, 'antitgupdate_removal': {}}

# 1) r5 dylib into both dirs
for d in DIRS:
    t = f'{d}/TGUpdateFix12.dylib'
    st, _, _ = usb.request(dev, 'PUT', quote(t), body=data,
                           headers={'Content-Type': 'application/octet-stream'})
    st2, _, back = usb.request(dev, 'GET', quote(t))
    out['r5_placement'][t] = {'put': st, 'get': st2, 'bytes': len(back),
                              'sha256': hashlib.sha256(back).hexdigest().upper() if st2 == 200 else None,
                              'ok': st2 == 200 and back == data}

# 2) remove AntiTGUpdate dylib + plist (backup bytes first)
for d in DIRS:
    for n in ['AntiTGUpdate.dylib', 'AntiTGUpdate.plist']:
        t = f'{d}/{n}'
        st, _, body = usb.request(dev, 'GET', quote(t))
        rec = {'get': st, 'bytes': len(body)}
        if st == 200:
            (BASE / 'device-backup').mkdir(exist_ok=True)
            (BASE / 'device-backup' / n.replace('/', '_')).write_bytes(body)
            rec['sha256'] = hashlib.sha256(body).hexdigest().upper()
            st2, _, _ = usb.request(dev, 'DELETE', quote(t))
            rec['delete'] = st2
            st3, _, _ = usb.request(dev, 'GET', quote(t))
            rec['get_after'] = st3
        out['antitgupdate_removal'][t] = rec

(BASE / 'swap-r5.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(out, ensure_ascii=True, indent=2))
