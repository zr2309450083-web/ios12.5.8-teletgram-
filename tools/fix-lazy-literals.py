"""General post-link repair for Zig 0.13 arm64 lazy-bind literal offsets.
Accepts any legacy-dyld_info dylib, verifies stub/pointer/helper/bind consistency,
and rewrites only zero literal fields that must reference a lazy-bind entry.
"""
from pathlib import Path
import hashlib
import json
import struct
import sys


def uleb(d, p):
    v = s = 0
    while True:
        b = d[p]; p += 1; v |= (b & 127) << s
        if not b & 128: return v, p
        s += 7


def sgn(v, bits): return v - (1 << bits) if v & (1 << (bits - 1)) else v


class M:
    def __init__(self, d):
        self.d = d
        magic, cpu, _, kind, cnt, cmdsz, _, _ = struct.unpack_from('<8I', d)
        assert (magic, cpu, kind) == (0xfeedfacf, 0x100000c, 6)
        self.seg, self.sec, self.cmd = [], {}, []
        p = 32
        for _ in range(cnt):
            c, z = struct.unpack_from('<II', d, p)
            self.cmd.append(c)
            if c == 0x19:
                nm, addr, vs, off, fs, mp, pr, ns, _f = struct.unpack_from('<16s4Q4I', d, p + 8)
                self.seg.append({'addr': addr, 'off': off, 'fs': fs, 'vs': vs})
                for i in range(ns):
                    q = p + 72 + 80 * i
                    n2, _g, a2, l2, o2, _al, _ro, _nr, _fl, r1, r2, _r3 = struct.unpack_from('<16s16s2Q8I', d, q)
                    self.sec[n2.rstrip(b'\0').decode()] = {'addr': a2, 'size': l2, 'off': o2, 'r1': r1, 'r2': r2}
            elif c == 0x80000022:
                self.info = struct.unpack_from('<10I', d, p + 8)
            elif c == 2:
                so, nn, st, ss = struct.unpack_from('<4I', d, p + 8)
                self.sym = []
                for i in range(nn):
                    ix, ty, se, de, va = struct.unpack_from('<IBBHQ', d, so + 16 * i)
                    self.sym.append(d[st + ix:st + ss].split(b'\0')[0].decode())
            elif c == 0xb:
                self.io, self.ic = struct.unpack_from('<2I', d, p + 56)
            elif c == 0xc:
                o = struct.unpack_from('<I', d, p + 8)[0]
                pass
            p += z
        assert p == 32 + cmdsz

    def off(self, a, n=4):
        for s in self.seg:
            if s['addr'] <= a and a + n <= s['addr'] + s['fs']:
                return s['off'] + a - s['addr']
        raise AssertionError(hex(a))

    def w(self, a): return struct.unpack_from('<I', self.d, self.off(a))[0]
    def q(self, a): return struct.unpack_from('<Q', self.d, self.off(a, 8))[0]

    def isym(self, sec, i):
        ix = sec['r1'] + i
        return self.sym[struct.unpack_from('<I', self.d, self.io + 4 * ix)[0]]

    def binds(self, lazy):
        o, l = self.info[6:8] if lazy else self.info[2:4]
        d = self.d[o:o + l]
        p = start = 0
        seg = loc = ord_ = 0
        name = ''
        out = []
        while p < len(d):
            b = d[p]; p += 1
            op, im = b & 240, b & 15
            if op == 0:
                if not lazy: break
                start = p; seg = loc = ord_ = 0; name = ''
            elif op == 0x10: ord_ = im
            elif op == 0x20: ord_, p = uleb(d, p)
            elif op == 0x40:
                e = d.index(0, p); name = d[p:e].decode(); p = e + 1
            elif op == 0x50: pass
            elif op == 0x70: seg = im; loc, p = uleb(d, p)
            elif op == 0x80:
                a, p = uleb(d, p); loc += a
            elif op == 0x90:
                out.append({'entry': start, 'addr': self.seg[seg]['addr'] + loc, 'name': name}); loc += 8
            else: raise AssertionError(hex(b))
        return out


def adrp_target(m, pc):
    w = m.w(pc)
    assert w & 0x9f00001f == 0x90000010
    return (pc & ~4095) + sgn(((w >> 5) & 0x7ffff) << 2 | ((w >> 29) & 3), 21) * 4096


def load_target(m, pc):
    base = adrp_target(m, pc)
    w = m.w(pc + 4)
    assert w & 0xffc003ff == 0xf9400210
    return base + ((w >> 10) & 4095) * 8


def fix(data, report):
    m = M(data)
    assert 0x1d not in m.cmd, 'refuse signed input'
    helper, lazy, stubs = m.sec['__stub_helper'], m.sec['__la_symbol_ptr'], m.sec['__stubs']
    n = lazy['size'] // 8
    recs = m.binds(True)
    assert len(recs) == n, (len(recs), n)
    out = bytearray(data)
    changed = 0
    rows = []
    for i in range(n):
        ptr = lazy['addr'] + 8 * i
        stub = stubs['addr'] + 12 * i
        assert load_target(m, stub) == ptr
        tgt = m.q(ptr)
        assert tgt == helper['addr'] + 24 + 12 * i
        w = m.w(tgt)
        lit = tgt + sgn((w >> 5) & 0x7ffff, 19) * 4
        assert lit == tgt + 8
        expect = [r for r in recs if r['addr'] == ptr][0]['entry']
        actual = m.w(lit)
        if actual != expect:
            assert actual == 0, (hex(lit), actual, expect)
            struct.pack_into('<I', out, m.off(lit), expect)
            changed += 1
        sym_la = m.isym(lazy, i)
        sym_st = m.isym(stubs, i)
        assert sym_la == sym_st
        rows.append({'symbol': sym_la, 'literal': hex(lit), 'entry': hex(expect)})
    report['lazy_imports'] = n
    report['literals_changed'] = changed
    report['imports'] = rows
    return bytes(out), report


if __name__ == '__main__':
    src, dst, rep = map(Path, sys.argv[1:4])
    assert not dst.exists() and not rep.exists()
    orig = src.read_bytes()
    fixed, report = fix(orig, {})
    dst.write_bytes(fixed)
    report['input_sha256'] = hashlib.sha256(orig).hexdigest()
    report['output_sha256'] = hashlib.sha256(fixed).hexdigest()
    rep.write_text(json.dumps(report, indent=2), encoding='utf8')
    print(json.dumps({k: v for k, v in report.items() if k != 'imports'}))
