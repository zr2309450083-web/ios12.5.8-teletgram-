"""Verify WebDAV DELETE works (rollback capability) using a throwaway file."""
import importlib.util
import json
from pathlib import Path
from urllib.parse import quote

BASE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('filza_usb', BASE / 'filza-usb.py')
usb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usb)

dev = usb.one_usb_device()
target = '/var/mobile/Documents/_delete-test.txt'
out = {}
st, _, _ = usb.request(dev, 'PUT', quote(target), body=b'x', headers={'Content-Type': 'text/plain'})
out['put'] = st
st, _, body = usb.request(dev, 'DELETE', quote(target))
out['delete'] = st
out['delete_body'] = body.decode('utf8', 'replace')[:200]
st, _, _ = usb.request(dev, 'GET', quote(target))
out['get_after_delete'] = st

# also probe whether DELETE would be permitted on the installed dylib path (no delete performed)
print(json.dumps(out, ensure_ascii=True, indent=2))
