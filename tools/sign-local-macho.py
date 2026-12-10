"""Apply and verify a minimal SHA-256 ad-hoc signature to a local Mach-O dylib."""
from pathlib import Path
import hashlib
import math
import struct
import sys


def sign_macho(original, identifier):
    data = bytearray(original)
    magic, cpu, sub, kind, count, command_bytes, flags, reserved = struct.unpack_from('<8I', data)
    assert (magic, cpu, kind) == (0xfeedfacf, 0x100000c, 6)
    cursor = 32
    earliest_section = len(data)
    linkedit = None
    for i in range(count):
        cmd, size = struct.unpack_from('<II', data, cursor)
        assert cmd != 0x1d, 'Input is already signed.'
        if cmd == 0x19:
            name = data[cursor+8:cursor+24].rstrip(b'\0')
            if name == b'__LINKEDIT': linkedit = cursor
            section_count = struct.unpack_from('<I', data, cursor + 64)[0]
            for j in range(section_count):
                s = cursor + 72 + 80*j
                section_size, offset = struct.unpack_from('<QI', data, s + 40)
                if offset and section_size: earliest_section = min(earliest_section, offset)
        cursor += size
    assert linkedit is not None and cursor == 32 + command_bytes
    assert cursor + 16 <= earliest_section and not any(data[cursor:cursor+16])
    signature_offset = (len(data) + 15) & ~15
    data.extend(b'\0' * (signature_offset - len(data)))
    page_size = 4096
    code_count = math.ceil(signature_offset / page_size)
    ident = identifier.encode('utf8') + b'\0'
    # CodeDirectory version 0x20100: 48-byte header including scatterOffset.
    code_directory_header = 48
    hash_offset = code_directory_header + len(ident)
    code_directory_length = hash_offset + code_count * 32
    superblob_length = 20 + code_directory_length
    signature_storage = (superblob_length + 15) & ~15
    struct.pack_into('<II', data, 16, count + 1, command_bytes + 16)
    struct.pack_into('<4I', data, cursor, 0x1d, 16, signature_offset, signature_storage)
    fileoff = struct.unpack_from('<Q', data, linkedit + 40)[0]
    link_size = signature_offset + signature_storage - fileoff
    struct.pack_into('<Q', data, linkedit + 32, (link_size + 16383) & ~16383)
    struct.pack_into('<Q', data, linkedit + 48, link_size)
    cd = bytearray(struct.pack('>9I4B2I',
        0xfade0c02, code_directory_length, 0x20100, 2,
        hash_offset, code_directory_header, 0, code_count, signature_offset,
        32, 2, 0, 12, 0, 0))
    assert len(cd) == code_directory_header
    cd += ident
    for i in range(code_count):
        cd += hashlib.sha256(data[i*page_size:min((i+1)*page_size, signature_offset)]).digest()
    assert len(cd) == code_directory_length
    sig = struct.pack('>5I', 0xfade0cc0, superblob_length, 1, 0, 20) + cd
    assert len(sig) == superblob_length
    sig += b'\0' * (signature_storage - len(sig))
    data += sig
    verify_signature(data)
    return bytes(data)


def verify_signature(data):
    cursor = 32
    for _ in range(struct.unpack_from('<I', data, 16)[0]):
        cmd, size = struct.unpack_from('<II', data, cursor)
        if cmd == 0x1d:
            start, length = struct.unpack_from('<II', data, cursor + 8)
            break
        cursor += size
    else: raise AssertionError('Missing signature')
    sig = data[start:start+length]
    assert struct.unpack_from('>3I', sig) == (0xfade0cc0, struct.unpack_from('>I',sig,4)[0], 1)
    slot, offset = struct.unpack_from('>2I', sig, 12)
    assert slot == 0
    cd = sig[offset:]
    cm, cl, version, flags, ho, io, specials, codes, limit = struct.unpack_from('>9I', cd)
    hs, ht, platform, shift = struct.unpack_from('>4B', cd,36)
    assert cm == 0xfade0c02 and hs == 32 and ht == 2 and limit == start
    assert specials == 0 and flags == 2
    assert codes == math.ceil(limit/(1<<shift))
    for i in range(codes):
        assert hashlib.sha256(data[i*(1<<shift):min((i+1)*(1<<shift),limit)]).digest() == cd[ho+32*i:ho+32*(i+1)]
    return {'code_pages_verified': codes, 'hash': 'SHA256', 'identifier':bytes(cd[io:]).split(b'\0')[0].decode()}


if __name__ == '__main__':
    source, target = map(Path, sys.argv[1:3])
    assert not target.exists(), 'Preserve existing signed binary.'
    result = sign_macho(source.read_bytes(), 'local.telegram.updatefix.ios12.v1')
    target.write_bytes(result)
    print(verify_signature(result))
