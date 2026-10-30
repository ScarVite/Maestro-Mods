"""UE 4.27 pak (v11) reader and writer. Reads unencrypted zlib/uncompressed paks, writes uncompressed paks."""
import hashlib, struct, zlib

MAGIC, VERSION, FOOTER = 0x5A6F12E1, 11, 221
MOUNT = '../../../'


def _fstr(v):
    return struct.pack('<i', len(v) + 1) + v.encode('ascii') + b'\0' if v else struct.pack('<i', 0)


class _R:
    def __init__(s, b): s.b, s.p = b, 0
    def take(s, n): v = s.b[s.p:s.p + n]; s.p += n; return v
    def u32(s): return struct.unpack('<I', s.take(4))[0]
    def i32(s): return struct.unpack('<i', s.take(4))[0]
    def u64(s): return struct.unpack('<Q', s.take(8))[0]
    def fstr(s):
        n = s.i32()
        if n == 0: return ''
        if n < 0: return s.take(-n * 2)[:-2].decode('utf-16-le')
        return s.take(n)[:-1].decode('utf-8', 'replace')


class PakReader:
    def __init__(self, path):
        f = self.f = open(path, 'rb')
        f.seek(0, 2); f.seek(f.tell() - FOOTER)
        ft = _R(f.read(FOOTER))
        ft.take(16); encrypted = ft.take(1)[0]
        magic, ver = ft.u32(), ft.u32()
        if magic != MAGIC or ver != VERSION or encrypted:
            raise ValueError(f'{path}: unsupported pak (magic={magic:#x} version={ver} encrypted={encrypted})')
        ioff, isz = ft.u64(), ft.u64(); ft.take(20)
        self.methods = [ft.take(32).rstrip(b'\0').decode() for _ in range(5)]
        f.seek(ioff); ix = _R(f.read(isz))
        mount = ix.fstr(); ix.i32(); ix.u64()
        if ix.i32(): ix.take(8 + 8 + 20)
        assert ix.i32(), 'pak has no full directory index'
        doff, dsz = ix.u64(), ix.u64(); ix.take(20)
        self.enc = ix.take(ix.i32())
        f.seek(doff); d = _R(f.read(dsz))
        self.files = {}
        for _ in range(d.i32()):
            dname = d.fstr()
            for _ in range(d.i32()):
                fname = d.fstr()
                self.files[(mount + dname + fname).replace(MOUNT, '').lstrip('/')] = d.i32()

    def _entry(self, eo):
        r = _R(self.enc); r.p = eo
        v = r.u32()
        if (v & 0x3f) == 0x3f: r.u32()
        nblk = (v >> 6) & 0xffff; encrypted = (v >> 22) & 1; cm = (v >> 23) & 0x3f
        off = r.u32() if v & (1 << 31) else r.u64()
        usz = r.u32() if v & (1 << 30) else r.u64()
        sz = (r.u32() if v & (1 << 29) else r.u64()) if cm else usz
        blocks = []
        if cm and nblk:
            blocks = [sz] if nblk == 1 and not encrypted else [r.u32() for _ in range(nblk)]
        assert not encrypted, 'encrypted entries unsupported'
        return off, usz, cm, blocks

    def read(self, path):
        off, usz, cm, blocks = self._entry(self.files[path])
        self.f.seek(off + 53 + (4 + 16 * len(blocks) if cm else 0))
        if not cm: return self.f.read(usz)
        method = self.methods[cm - 1].lower()
        if method != 'zlib': raise ValueError(f'{path}: unsupported compression {method}')
        return b''.join(zlib.decompress(self.f.read(b)) for b in blocks)


def _fnv64(path, seed):
    h = (0xcbf29ce484222325 + seed) & 0xFFFFFFFFFFFFFFFF
    for b in path.lower().encode('utf-16-le'):
        h = ((h ^ b) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h


def write_pak(out_path, files):
    """files: {'Maestro/Content/...': bytes}. Writes an uncompressed v11 pak like UnrealPak 4.27 does."""
    seed = zlib.crc32(out_path.replace('\\', '/').rsplit('/', 1)[-1].lower().encode())
    data, enc, enc_off = bytearray(), bytearray(), {}
    for rel in sorted(files):
        body = files[rel]
        off = len(data)
        data += struct.pack('<qqqI', 0, len(body), len(body), 0) + hashlib.sha1(body).digest() + b'\0' + struct.pack('<I', 0)
        data += body
        enc_off[rel] = len(enc)
        assert off < 2 ** 32 and len(body) < 2 ** 32
        enc += struct.pack('<III', (1 << 31) | (1 << 30) | (1 << 29), off, len(body))

    dirs = {'/': {}}
    for rel in files:
        d, name = rel.rsplit('/', 1)
        dirs.setdefault(d + '/', {})[name] = enc_off[rel]
        while '/' in d:  # every parent directory gets an (empty) entry too
            d = d.rsplit('/', 1)[0]
            dirs.setdefault(d + '/', {})
    dir_index = struct.pack('<i', len(dirs)) + b''.join(
        _fstr(d) + struct.pack('<i', len(fs)) + b''.join(_fstr(n) + struct.pack('<i', o) for n, o in sorted(fs.items()))
        for d, fs in sorted(dirs.items()))
    path_hash = struct.pack('<i', len(files)) + b''.join(
        struct.pack('<Qi', _fnv64(rel, seed), enc_off[rel]) for rel in sorted(files)) + dir_index  # pruned index = full

    index_off = len(data)
    head = _fstr(MOUNT) + struct.pack('<iQ', len(files), seed)
    tail = struct.pack('<i', len(enc)) + bytes(enc) + struct.pack('<i', 0)
    index_size = len(head) + 2 * (4 + 8 + 8 + 20) + len(tail)
    ph_off = index_off + index_size
    dir_off = ph_off + len(path_hash)
    index = (head + struct.pack('<iQQ', 1, ph_off, len(path_hash)) + hashlib.sha1(path_hash).digest()
             + struct.pack('<iQQ', 1, dir_off, len(dir_index)) + hashlib.sha1(dir_index).digest() + tail)
    assert len(index) == index_size
    footer = (b'\0' * 16 + b'\0' + struct.pack('<IIQQ', MAGIC, VERSION, index_off, len(index))
              + hashlib.sha1(index).digest() + b'\0' * 32 * 5)
    with open(out_path, 'wb') as f:
        f.write(data); f.write(index); f.write(path_hash); f.write(dir_index); f.write(footer)
