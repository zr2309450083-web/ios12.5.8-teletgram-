"""Semantically verify arm64 legacy Mach-O stubs and repair Zig 0.13 lazy literals.
The repair accepts only the preserved r2 unsigned build and writes a NEW file.
It changes only uint32 bind-stream offsets in existing __stub_helper literals.
"""
from pathlib import Path
import hashlib
import json
import struct
import sys


def uleb(data, pos):
    value = shift = 0
    while True:
        b = data[pos]
        pos += 1
        value |= (b & 127) << shift
        if not b & 128:
            return value, pos
        shift += 7
        assert shift < 64


def signed(value, bits):
    return value - (1 << bits) if value & (1 << (bits - 1)) else value


class MachO:
    def __init__(self, data):
        self.data = data
        magic, cpu, _, kind, count, cmdsize, _, _ = struct.unpack_from('<8I', data)
        assert (magic, cpu, kind) == (0xfeedfacf, 0x100000c, 6)
        self.segments, self.sections, self.loads, self.commands = [], {}, [], []
        pos = 32
        for _ in range(count):
            cmd, size = struct.unpack_from('<II', data, pos)
            assert size >= 8 and size % 8 == 0 and pos + size <= 32 + cmdsize
            self.commands.append(cmd)
            if cmd == 0x19:
                name, addr, vmsize, offset, filesize, maxprot, prot, nsec, flags = struct.unpack_from('<16s4Q4I', data, pos + 8)
                assert offset + filesize <= len(data)
                self.segments.append({'name': name.rstrip(b'\0').decode(), 'addr': addr,
                                      'size': vmsize, 'offset': offset, 'filesize': filesize, 'prot': prot})
                for i in range(nsec):
                    p = pos + 72 + 80 * i
                    name, seg, addr, length, off, align, reloff, nrel, fl, r1, r2, r3 = struct.unpack_from('<16s16s2Q8I', data, p)
                    key = name.rstrip(b'\0').decode()
                    assert key not in self.sections
                    self.sections[key] = {'addr': addr, 'size': length, 'offset': off, 'flags': fl, 'r1': r1, 'r2': r2}
            elif cmd == 0x80000022:
                self.info = struct.unpack_from('<10I', data, pos + 8)
            elif cmd == 2:
                symoff, nsyms, stroff, strsize = struct.unpack_from('<4I', data, pos + 8)
                self.symbols = []
                for i in range(nsyms):
                    ix, ty, sec, desc, val = struct.unpack_from('<IBBHQ', data, symoff + 16 * i)
                    assert ix < strsize
                    name = data[stroff + ix:stroff + strsize].split(b'\0')[0].decode()
                    self.symbols.append({'name': name, 'ordinal': desc >> 8, 'type': ty, 'value': val})
            elif cmd == 0xb:
                self.indoff, self.indcount = struct.unpack_from('<2I', data, pos + 56)
            elif cmd == 0xc:
                off = struct.unpack_from('<I', data, pos + 8)[0]
                self.loads.append(data[pos + off:pos + size].split(b'\0')[0].decode())
            pos += size
        assert pos == 32 + cmdsize
        assert not any(c in self.commands for c in (0x80000034, 0x80000035))

    def offset(self, addr, length=4):
        for seg in self.segments:
            if seg['addr'] <= addr and addr + length <= seg['addr'] + seg['filesize']:
                return seg['offset'] + addr - seg['addr']
        raise AssertionError(f'Address outside file-backed segment: {addr:#x}')

    def word(self, addr):
        return struct.unpack_from('<I', self.data, self.offset(addr))[0]

    def pointer(self, addr):
        return struct.unpack_from('<Q', self.data, self.offset(addr, 8))[0]

    def indirect_symbol(self, section, index):
        ix = section['r1'] + index
        assert ix < self.indcount
        si = struct.unpack_from('<I', self.data, self.indoff + 4 * ix)[0]
        assert si < len(self.symbols)
        return self.symbols[si]

    def binds(self, lazy=False):
        off, length = self.info[6:8] if lazy else self.info[2:4]
        data = self.data[off:off + length]
        pos = start = 0
        seg = loc = ordinal = 0
        name, bindtype = '', 1
        records = []
        while pos < len(data):
            b = data[pos]
            pos += 1
            op, imm = b & 240, b & 15
            if op == 0:
                if not lazy:
                    break
                start = pos
                seg = loc = ordinal = 0
                name, bindtype = '', 1
            elif op == 0x10:
                ordinal = imm
            elif op == 0x20:
                ordinal, pos = uleb(data, pos)
            elif op == 0x40:
                assert imm == 0
                end = data.index(0, pos)
                name, pos = data[pos:end].decode(), end + 1
            elif op == 0x50:
                bindtype = imm
            elif op == 0x70:
                seg = imm
                loc, pos = uleb(data, pos)
            elif op == 0x80:
                add, pos = uleb(data, pos)
                loc += add
            elif op == 0x90:
                assert bindtype == 1 and name and 1 <= ordinal <= len(self.loads)
                assert seg < len(self.segments) and loc + 8 <= self.segments[seg]['size']
                records.append({'entry': start, 'address': self.segments[seg]['addr'] + loc,
                                'name': name, 'ordinal': ordinal})
                loc += 8
            else:
                raise AssertionError(f'Unexpected bind opcode {b:#x}')
        return records

    def rebases(self):
        off, length = self.info[:2]
        data = self.data[off:off + length]
        pos = seg = loc = 0
        result = set()
        while pos < len(data):
            b = data[pos]
            pos += 1
            op, imm = b & 240, b & 15
            if op == 0:
                break
            if op == 0x10:
                assert imm == 1
                continue
            if op == 0x20:
                seg = imm
                loc, pos = uleb(data, pos)
                continue
            if op == 0x30:
                add, pos = uleb(data, pos)
                loc += add
                continue
            if op == 0x40:
                loc += imm * 8
                continue
            if op == 0x50:
                count, skip = imm, 0
            elif op == 0x60:
                count, pos = uleb(data, pos)
                skip = 0
            elif op == 0x70:
                count = 1
                skip, pos = uleb(data, pos)
            elif op == 0x80:
                count, pos = uleb(data, pos)
                skip, pos = uleb(data, pos)
            else:
                raise AssertionError(f'Unexpected rebase opcode {b:#x}')
            for _ in range(count):
                assert loc + 8 <= self.segments[seg]['size']
                address = self.segments[seg]['addr'] + loc
                assert address not in result
                result.add(address)
                loc += 8 + skip
        return result


def adrp(m, pc, reg):
    w = m.word(pc)
    assert w & 0x9f00001f == 0x90000000 | reg
    imm = ((w >> 5) & 0x7ffff) << 2 | ((w >> 29) & 3)
    return (pc & ~4095) + signed(imm, 21) * 4096


def load_target(m, pc):
    base = adrp(m, pc, 16)
    w = m.word(pc + 4)
    assert w & 0xffc003ff == 0xf9400210
    return base + ((w >> 10) & 4095) * 8


def analyze(data):
    m = MachO(data)
    helper, lazy, stubs, got = (m.sections[n] for n in ('__stub_helper', '__la_symbol_ptr', '__stubs', '__got'))
    h = helper['addr']
    count = lazy['size'] // 8
    assert lazy['size'] % 8 == 0 and helper['size'] == 24 + 12 * count
    assert stubs['size'] == count * 12 and stubs['r2'] == 12
    assert m.word(h + 8) == 0xa9bf47f0 and m.word(h + 20) == 0xd61f0200
    private_page = adrp(m, h, 17)
    add = m.word(h + 4)
    assert add & 0xffc003ff == 0x91000231
    private_addr = private_page + ((add >> 10) & 4095)
    assert private_addr == m.sections['__data']['addr']
    binder_addr = load_target(m, h + 12)
    binds, rebase = m.binds(), m.rebases()
    binder = [r for r in binds if r['address'] == binder_addr and r['name'] == 'dyld_stub_binder']
    binder_valid = len(binder) == 1 and got['addr'] <= binder_addr < got['addr'] + got['size']
    if binder_valid:
        assert m.loads[binder[0]['ordinal'] - 1] == '/usr/lib/libSystem.B.dylib'
    init = m.sections['__mod_init_func']
    assert init['size'] == 8 and init['addr'] in rebase
    initaddr = m.pointer(init['addr'])
    assert m.sections['__text']['addr'] <= initaddr < m.sections['__text']['addr'] + m.sections['__text']['size']
    records = m.binds(lazy=True)
    assert len(records) == count and len({r['address'] for r in records}) == count
    rows, mismatches = [], []
    for i in range(count):
        ptr = lazy['addr'] + 8 * i
        assert ptr in rebase
        stub = stubs['addr'] + 12 * i
        assert load_target(m, stub) == ptr and m.word(stub + 8) == 0xd61f0200
        target = m.pointer(ptr)
        assert target == h + 24 + 12 * i
        w = m.word(target)
        assert w & 0xff00001f == 0x18000010
        literal = target + signed((w >> 5) & 0x7ffff, 19) * 4
        assert literal == target + 8
        branch = m.word(target + 4)
        assert branch & 0xfc000000 == 0x14000000
        assert target + 4 + signed(branch & 0x3ffffff, 26) * 4 == h
        symbol = m.indirect_symbol(lazy, i)
        assert m.indirect_symbol(stubs, i)['name'] == symbol['name']
        record, = [r for r in records if r['address'] == ptr]
        assert record['name'] == symbol['name'] and record['ordinal'] == symbol['ordinal']
        actual = m.word(literal)
        row = {'symbol': symbol['name'], 'ordinal': symbol['ordinal'], 'stub': stub, 'pointer': ptr,
               'helper': target, 'literal_file_offset': m.offset(literal),
               'actual_entry': actual, 'expected_entry': record['entry']}
        rows.append(row)
        if actual != record['entry']:
            mismatches.append(row)
    return {'sha256': hashlib.sha256(data).hexdigest(), 'binder_got_address': binder_addr,
            'binder_valid': binder_valid, 'constructor_rebased': True, 'lazy_pointer_rebases': count,
            'lazy_imports': count, 'literal_mismatch_count': len(mismatches),
            'valid_lazy_linkage': binder_valid and not mismatches, 'imports': rows}


def repair(data):
    assert hashlib.sha256(data).hexdigest() == '78614f126663b4fc1b84bcf779501791845aa75b35008c3bf9e9ed83f525cea4', 'Only the audited r2 unsigned build is accepted.'
    m = MachO(data)
    assert 0x1d not in m.commands, 'Repair only unsigned input; sign the new output afterwards.'
    before = analyze(data)
    assert before['binder_valid'], 'Resolve dyld_stub_binder through libSystem first.'
    assert before['lazy_imports'] == 19 and before['literal_mismatch_count'] == 18
    result = bytearray(data)
    allowed = set()
    for row in before['imports']:
        assert row['actual_entry'] == 0, 'Only the known Zig 0.13 zero-literal defect is supported.'
        pos = row['literal_file_offset']
        struct.pack_into('<I', result, pos, row['expected_entry'])
        allowed.update(range(pos, pos + 4))
    assert len(result) == len(data)
    assert all(i in allowed for i, (a, b) in enumerate(zip(data, result)) if a != b)
    after = analyze(result)
    assert after['valid_lazy_linkage']
    return bytes(result), before, after


if __name__ == '__main__':
    mode, source = sys.argv[1:3]
    source = Path(source)
    if mode == 'check':
        report = analyze(source.read_bytes())
        print(json.dumps(report, indent=2))
        sys.exit(0 if report['valid_lazy_linkage'] else 1)
    assert mode == 'repair'
    target, report_path = map(Path, sys.argv[3:5])
    assert not target.exists() and not report_path.exists()
    original = source.read_bytes()
    fixed, before, after = repair(original)
    target.write_bytes(fixed)
    report_path.write_text(json.dumps({'input': str(source), 'output': str(target), 'before': before,
                                      'after': after, 'change': 'Only lazy-bind helper uint32 literals',
                                      'reference': 'https://github.com/ziglang/zig/blob/0.13.0/src/link/MachO/synthetic.zig'}, indent=2), encoding='utf8')
    print(json.dumps({k: after[k] for k in after if k != 'imports'}, indent=2))
