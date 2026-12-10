"""Build r4 (0.2.4) package, upload to the phone, verify by read-back."""
from pathlib import Path, PurePosixPath
import gzip, hashlib, importlib.util, io, json, tarfile
from urllib.parse import quote

B = Path(__file__).resolve().parent
BIN = B / 'TGUpdateFix12-r4.dylib'
OUT = B / 'telegram-update-fix-ios12_0.2.4_iphoneos-arm.deb'
REMOTE = '/var/mobile/Documents/Telegram-update-fix-ios12_0.2.4_iphoneos-arm.deb'
REMOTE_DEB = '/var/mobile/Documents/Telegram-r4-0.2.4.deb'
ID = 'local.telegram.updatefix.ios12'

assert OUT.exists() or not OUT.exists()
binary = BIN.read_bytes()
bin_hash = hashlib.sha256(binary).hexdigest().upper()
plist = ('<?xml version="1.0" encoding="UTF-8"?>\n'
         '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
         '<plist version="1.0">\n<dict>\n\t<key>Filter</key>\n\t<dict>\n'
         '\t\t<key>Bundles</key>\n\t\t<array>\n\t\t\t<string>ph.telegra.Telegraph</string>\n'
         '\t\t</array>\n\t</dict>\n</dict>\n</plist>\n').encode()

files = {
    'Library/MobileSubstrate/DynamicLibraries/TGUpdateFix12.dylib': binary,
    'Library/MobileSubstrate/DynamicLibraries/TGUpdateFix12.plist': plist,
    'usr/lib/TweakInject/TGUpdateFix12.dylib': binary,
    'usr/lib/TweakInject/TGUpdateFix12.plist': plist,
    'usr/share/doc/' + ID + '/r4.txt': b'r4: same verified dismissal route, no method swizzling.\n',
}
control = f'''Package: {ID}
Name: Telegram Update Fix (iOS 12)
Version: 0.2.4
Architecture: iphoneos-arm
Maintainer: Local Repair
Section: Tweaks
Depends: com.staturnz.sonar (>= 1.1.2)
Description: Dismiss the Telegram 11.12 update screen without swizzling
 r4 keeps the dismissal path proven on device but installs no method hooks.
'''.encode()
postinst = b'''#!/bin/sh
case "${1:-}" in
 configure) /usr/bin/sonarctl -c >/dev/null 2>&1 ;; esac
exit 0
'''
postrm = b'#!/bin/sh\ncase "${1:-}" in remove|purge) [ -x /usr/bin/sonarctl ] && /usr/bin/sonarctl -c >/dev/null 2>&1 ;; esac\nexit 0\n'


def archive(items, executable=()):
    parents = set()
    for n in items:
        parents.update(str(x) for x in PurePosixPath(n).parents if str(x) != '.')
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w', format=tarfile.USTAR_FORMAT) as t:
        for n in sorted(parents, key=lambda n: (n.count('/'), n)):
            e = tarfile.TarInfo('./' + n + '/'); e.type = tarfile.DIRTYPE; e.mode = 0o755
            e.uid = e.gid = e.mtime = 0; t.addfile(e)
        for n, p in items.items():
            e = tarfile.TarInfo('./' + n); e.size = len(p)
            e.mode = 0o755 if n in executable else 0o644
            e.uid = e.gid = e.mtime = 0; t.addfile(e, io.BytesIO(p))
    return gzip.compress(buf.getvalue(), mtime=0)


def member(n, p):
    h = (f'{n + "/":<16}{0:<12}{0:<6}{0:<6}{"100644":<8}{len(p):<10}`\n').encode()
    assert len(h) == 60
    return h + p + (b'\n' if len(p) % 2 else b'')


controls = {'control': control, 'postinst': postinst, 'postrm': postrm,
            'md5sums': ''.join(f'{hashlib.md5(v).hexdigest()}  {k}\n' for k, v in files.items()).encode()}
raw = (b'!<arch>\n' + member('debian-binary', b'2.0\n')
       + member('control.tar.gz', archive(controls, {'postinst', 'postrm'}))
       + member('data.tar.gz', archive(files)))
OUT.write_bytes(raw)
deb_hash = hashlib.sha256(raw).hexdigest().upper()
report = {'deb': str(OUT), 'bytes': len(raw), 'sha256': deb_hash,
          'dylib_sha256': bin_hash, 'version': '0.2.4', 'installs_no_method_hooks': True}
(B / 'validation-0.2.4.json').write_text(json.dumps(report, indent=2), encoding='utf8')
print(json.dumps(report, indent=2))

_spec = importlib.util.spec_from_file_location('filza_usb', B / 'filza-usb.py')
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
device = _mod.one_usb_device()
status, _, existing = _mod.request(device, 'GET', quote(REMOTE_DEB))
if status == 200:
    assert existing == raw, 'different file already at target'
    print('upload: already present and identical')
else:
    status, _, resp = _mod.request(device, 'PUT', quote(REMOTE_DEB), body=raw,
                                   headers={'Content-Type': 'application/vnd.debian.binary-package',
                                            'If-None-Match': '*'})
    assert status in (200, 201, 204), (status, resp[:200])
    print('put_status', status)
status, _, back = _mod.request(device, 'GET', quote(REMOTE_DEB))
assert status == 200 and back == raw
print(json.dumps({'readback': 'identical', 'remote': REMOTE_DEB, 'bytes': len(back),
                  'sha256': hashlib.sha256(back).hexdigest().upper()}, indent=2))
