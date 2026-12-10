"""1) read dpkg status for our package; 2) place r4 dylib+plist via WebDAV PUT; 3) verify."""
import hashlib
import importlib.util
import io
import json
import tarfile
from pathlib import Path
from urllib.parse import quote

BASE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('filza_usb', BASE / 'filza-usb.py')
usb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usb)

DEB = BASE / 'telegram-update-fix-ios12_0.2.4_iphoneos-arm.deb'
DYLIB_SHA = '9E207A93EF814C373AEFD6F15B3E03F093519F015B448559B426988EDF6CAAC1'

# extract payload bytes straight from the validated deb
raw = DEB.read_bytes()
off = raw.find(b'!<arch>\n') + 8
payload = {}
while off < len(raw):
    hdr = raw[off:off + 60]
    name = hdr[:16].decode().strip()
    size = int(hdr[48:58].decode().strip())
    off += 60
    data = raw[off:off + size]
    off += size + (size & 1)
    if name.startswith('data.tar'):
        t = tarfile.open(fileobj=io.BytesIO(data))
        for m in t.getmembers():
            if m.isfile() and ('TGUpdateFix12.dylib' in m.name or 'TGUpdateFix12.plist' in m.name):
                payload.setdefault(Path(m.name).name, t.extractfile(m).read())

assert hashlib.sha256(payload['TGUpdateFix12.dylib']).hexdigest().upper() == DYLIB_SHA

dev = usb.one_usb_device()
out = {'device_id': dev}

# --- dpkg status ---
status, _, body = usb.request(dev, 'GET', '/var/lib/dpkg/status')
text = body.decode('utf8', 'replace')
(BASE / 'device-dpkg-status.txt').write_bytes(body)
blocks = [b for b in text.split('\n\n') if 'local.telegram.updatefix.ios12' in b]
out['dpkg_status'] = {'http': status, 'bytes': len(body), 'block': blocks[-1] if blocks else None}

# --- place files ---
targets = ['/usr/lib/TweakInject', '/Library/MobileSubstrate/DynamicLibraries']
names = ['TGUpdateFix12.dylib', 'TGUpdateFix12.plist']
results = {}
for d in targets:
    for n in names:
        body_bytes = payload[n]
        status, _, resp = usb.request(
            dev, 'PUT', quote(f'{d}/{n}'), body=body_bytes,
            headers={'Content-Type': 'application/octet-stream'})
        st2, _, back = usb.request(dev, 'GET', quote(f'{d}/{n}'))
        results[f'{d}/{n}'] = {
            'put': status, 'get': st2, 'bytes': len(back),
            'sha256': hashlib.sha256(back).hexdigest().upper() if st2 == 200 else None,
            'identical': st2 == 200 and back == body_bytes,
        }
out['writes'] = results

# --- are the two dirs the same physical directory? ---
st, _, back = usb.request(dev, 'GET', quote('/Library/MobileSubstrate/DynamicLibraries/TGUpdateFix12.dylib'))
out['library_copy'] = {'status': st, 'bytes': len(back),
                       'sha256': hashlib.sha256(back).hexdigest().upper() if st == 200 else None}
(BASE / 'place-r4-result.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(out, ensure_ascii=True, indent=2))
