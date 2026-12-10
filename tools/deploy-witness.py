"""Deploy TGWitness (51.5 KB watchdog) next to r4; verify read-back."""
import hashlib
import importlib.util
import json
from pathlib import Path
from urllib.parse import quote

BASE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('filza_usb', BASE / 'filza-usb.py')
usb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usb)

DYLIB = BASE / 'TGWitness.dylib'
PLIST = (BASE / 'TGWitness.plist')
if not PLIST.exists():
    PLIST.write_bytes(('<?xml version="1.0" encoding="UTF-8"?>\n'
                       '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                       '<plist version="1.0">\n<dict>\n\t<key>Filter</key>\n\t<dict>\n'
                       '\t\t<key>Bundles</key>\n\t\t<array>\n\t\t\t<string>ph.telegra.Telegraph</string>\n'
                       '\t\t</array>\n\t</dict>\n</dict>\n</plist>\n').encode())
bin_data = DYLIB.read_bytes()
plist_data = PLIST.read_bytes()

dev = usb.one_usb_device()
out = {'bytes': len(bin_data),
       'sha256': hashlib.sha256(bin_data).hexdigest().upper(), 'files': {}}
for d in ['/usr/lib/TweakInject', '/Library/MobileSubstrate/DynamicLibraries']:
    for name, blob in [('TGWitness.dylib', bin_data), ('TGWitness.plist', plist_data)]:
        t = f'{d}/{name}'
        st, _, _ = usb.request(dev, 'PUT', quote(t), body=blob,
                               headers={'Content-Type': 'application/octet-stream'})
        st2, _, back = usb.request(dev, 'GET', quote(t))
        out['files'][t] = {'put': st, 'get': st2, 'bytes': len(back),
                           'identical': st2 == 200 and back == blob}

# r4 must still be present and untouched
st, _, back = usb.request(dev, 'GET', quote('/usr/lib/TweakInject/TGUpdateFix12.dylib'))
out['r4_still_present'] = {'status': st, 'bytes': len(back),
                           'sha256': hashlib.sha256(back).hexdigest().upper() if st == 200 else None}
print(json.dumps(out, ensure_ascii=True, indent=2))
