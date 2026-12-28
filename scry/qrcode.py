"""Tiny dependency-free QR encoder (byte mode), enough for landing links.

Pure stdlib. Encodes an ASCII/UTF-8 string as a QR Code (versions 1-10, error
correction level M by default) and renders it as an SVG string, so the dashboard
can show a scannable code for the capture link without any third-party library.

The algorithm follows the QR spec: byte-mode data encoding, Reed-Solomon error
correction over GF(256), the standard module layout (finders, timing, alignment,
format/version information), and data masking with the four penalty rules. It is
deliberately small and covers only what scry needs (short URLs), not the full
range of versions, modes, or ECI.
"""

from __future__ import annotations

# --- GF(256) arithmetic, primitive polynomial 0x11d ----------------------
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(n: int) -> list[int]:
    poly = [1]
    for i in range(n):
        new = [0] * (len(poly) + 1)
        for j, coef in enumerate(poly):
            new[j] ^= _gf_mul(coef, 1)
            new[j + 1] ^= _gf_mul(coef, _EXP[i])
        poly = new
    return poly


def _rs_ec(data: list[int], n: int) -> list[int]:
    gen = _rs_generator(n)
    rem = [0] * n
    for b in data:
        factor = b ^ rem[0]
        rem = rem[1:] + [0]
        for i in range(n):
            rem[i] ^= _gf_mul(gen[i + 1], factor)
    return rem


# --- per-version tables (levels L and M, versions 1-10) ------------------
# (ec_per_block, [(num_blocks, data_codewords_per_block), ...])
_BLOCKS = {
    (1, "L"): (7, [(1, 19)]), (1, "M"): (10, [(1, 16)]),
    (2, "L"): (10, [(1, 34)]), (2, "M"): (16, [(1, 28)]),
    (3, "L"): (15, [(1, 55)]), (3, "M"): (26, [(1, 44)]),
    (4, "L"): (20, [(1, 80)]), (4, "M"): (18, [(2, 32)]),
    (5, "L"): (26, [(1, 108)]), (5, "M"): (24, [(2, 43)]),
    (6, "L"): (18, [(2, 68)]), (6, "M"): (16, [(4, 27)]),
    (7, "L"): (20, [(2, 78)]), (7, "M"): (18, [(4, 31)]),
    (8, "L"): (24, [(2, 97)]), (8, "M"): (22, [(2, 38), (2, 39)]),
    (9, "L"): (30, [(2, 116)]), (9, "M"): (22, [(3, 36), (2, 37)]),
    (10, "L"): (18, [(2, 68), (2, 69)]), (10, "M"): (26, [(4, 43), (1, 44)]),
}
# alignment pattern centre coordinates per version
_ALIGN = {
    1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34],
    7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50],
}
_EC_FORMAT = {"L": 1, "M": 0, "Q": 3, "H": 2}
_MAX_VERSION = 10


def _data_codewords(version: int, ec: str) -> int:
    _, blocks = _BLOCKS[(version, ec)]
    return sum(n * d for n, d in blocks)


def _char_count_bits(version: int) -> int:
    return 8 if version <= 9 else 16


def _choose_version(length: int, ec: str) -> int:
    for v in range(1, _MAX_VERSION + 1):
        need = 4 + _char_count_bits(v) + 8 * length
        if need <= _data_codewords(v, ec) * 8:
            return v
    raise ValueError("data too long for a small QR code")


# --- bit-stream assembly -------------------------------------------------
def _codewords(data: bytes, version: int, ec: str) -> list[int]:
    total = _data_codewords(version, ec)
    bits: list[int] = []

    def put(value: int, n: int) -> None:
        for i in range(n - 1, -1, -1):
            bits.append((value >> i) & 1)

    put(0b0100, 4)                       # byte mode
    put(len(data), _char_count_bits(version))
    for b in data:
        put(b, 8)
    cap = total * 8
    put(0, min(4, cap - len(bits)))      # terminator
    while len(bits) % 8:                 # pad to byte boundary
        bits.append(0)
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = [0xEC, 0x11]
    i = 0
    while len(words) < total:            # pad codewords
        words.append(pad[i % 2])
        i += 1
    return words


def _interleave(words: list[int], version: int, ec: str) -> list[int]:
    ec_count, groups = _BLOCKS[(version, ec)]
    blocks: list[list[int]] = []
    pos = 0
    for num, size in groups:
        for _ in range(num):
            blocks.append(words[pos:pos + size])
            pos += size
    ec_blocks = [_rs_ec(b, ec_count) for b in blocks]

    out: list[int] = []
    maxlen = max(len(b) for b in blocks)
    for i in range(maxlen):
        for b in blocks:
            if i < len(b):
                out.append(b[i])
    for i in range(ec_count):
        for b in ec_blocks:
            out.append(b[i])
    return out


# --- module matrix -------------------------------------------------------
def _bit(x: int, i: int) -> int:
    return (x >> i) & 1


class _Grid:
    def __init__(self, version: int):
        self.version = version
        self.size = 17 + 4 * version
        self.mod = [[False] * self.size for _ in range(self.size)]
        self.fn = [[False] * self.size for _ in range(self.size)]

    def _set_fn(self, r: int, c: int, dark: bool) -> None:
        self.mod[r][c] = dark
        self.fn[r][c] = True

    def draw_function(self, ec: str) -> None:
        size = self.size
        for i in range(size):                # timing
            self._set_fn(6, i, i % 2 == 0)
            self._set_fn(i, 6, i % 2 == 0)
        for (cr, cc) in ((3, 3), (3, size - 4), (size - 4, 3)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    r, c = cr + dy, cc + dx
                    if 0 <= r < size and 0 <= c < size:
                        dist = max(abs(dx), abs(dy))
                        self._set_fn(r, c, dist != 2 and dist != 4)
        centres = _ALIGN[self.version]
        last = centres[-1] if centres else 0
        for cr in centres:
            for cc in centres:
                if (cr, cc) in ((6, 6), (6, last), (last, 6)):  # overlap the finders
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self._set_fn(cr + dy, cc + dx, max(abs(dx), abs(dy)) != 1)
        self._reserve_format()
        if self.version >= 7:
            self._reserve_version()

    def _format_cells(self) -> list[tuple[int, int]]:
        """The 15 format-info module positions, in bit order (bit 14 .. bit 0)."""
        size = self.size
        copy1 = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
                 (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
        copy2 = [(size - 1 - j, 8) for j in range(7)] + [(8, size - 8 + j) for j in range(8)]
        return copy1, copy2

    def _reserve_format(self) -> None:
        copy1, copy2 = self._format_cells()
        for (r, c) in copy1 + copy2:
            self.fn[r][c] = True
        self._set_fn(self.size - 8, 8, True)      # dark module

    def _reserve_version(self) -> None:
        size = self.size
        for i in range(6):
            for j in range(3):
                self.fn[size - 11 + j][i] = True
                self.fn[i][size - 11 + j] = True

    def place_data(self, stream: list[int]) -> None:
        size = self.size
        idx = 0
        col = size - 1
        upward = True
        while col > 0:
            if col == 6:
                col = 5
            for i in range(size):
                row = (size - 1 - i) if upward else i
                for c in (col, col - 1):
                    if not self.fn[row][c]:
                        bit = stream[idx] if idx < len(stream) else 0
                        self.mod[row][c] = bool(bit)
                        idx += 1
            upward = not upward
            col -= 2

    def apply_mask(self, mask: int) -> None:
        for r in range(self.size):
            for c in range(self.size):
                if self.fn[r][c]:
                    continue
                if _mask_bit(mask, r, c):
                    self.mod[r][c] = not self.mod[r][c]

    def draw_format(self, ec: str, mask: int) -> None:
        data = (_EC_FORMAT[ec] << 3) | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = ((data << 10) | rem) ^ 0x5412   # 15 bits, bit 14 is the MSB
        copy1, copy2 = self._format_cells()
        for seq in (copy1, copy2):
            for k, (r, c) in enumerate(seq):     # bit 14 first (MSB-first)
                self.mod[r][c] = bool(_bit(bits, 14 - k))
        self.mod[self.size - 8][8] = True        # dark module

    def draw_version(self) -> None:
        if self.version < 7:
            return
        size = self.size
        rem = self.version
        for _ in range(12):
            rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
        bits = (self.version << 12) | rem
        for i in range(18):
            b = bool(_bit(bits, i))
            a, d = size - 11 + i % 3, i // 3
            self.mod[a][d] = b
            self.mod[d][a] = b

    def penalty(self) -> int:
        size = self.size
        mod = self.mod
        score = 0
        # rule 1: runs of 5+ same colour
        for line in (mod, list(zip(*mod))):
            for row in line:
                run = 1
                for i in range(1, size):
                    if row[i] == row[i - 1]:
                        run += 1
                    else:
                        if run >= 5:
                            score += 3 + (run - 5)
                        run = 1
                if run >= 5:
                    score += 3 + (run - 5)
        # rule 2: 2x2 blocks
        for r in range(size - 1):
            for c in range(size - 1):
                if mod[r][c] == mod[r][c + 1] == mod[r + 1][c] == mod[r + 1][c + 1]:
                    score += 3
        # rule 3: finder-like pattern 1:1:3:1:1 with 4 light
        pat1 = [True, False, True, True, True, False, True, False, False, False, False]
        pat2 = list(reversed(pat1))
        rows = [list(row) for row in mod]
        cols = [list(c) for c in zip(*mod)]
        for lines in (rows, cols):
            for row in lines:
                for i in range(size - 10):
                    seg = row[i:i + 11]
                    if seg == pat1 or seg == pat2:
                        score += 40
        # rule 4: dark proportion
        dark = sum(1 for row in mod for v in row if v)
        pct = dark * 100 // (size * size)
        k = 0
        while pct < 50 - 5 * (k + 1) or pct > 50 + 5 * (k + 1):
            k += 1
        score += k * 10
        return score


def _mask_bit(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask == 5:
        return (r * c) % 2 + (r * c) % 3 == 0
    if mask == 6:
        return ((r * c) % 2 + (r * c) % 3) % 2 == 0
    return ((r + c) % 2 + (r * c) % 3) % 2 == 0


def matrix(text: str, ec: str = "M", mask: int | None = None) -> list[list[bool]]:
    """Return the QR module matrix (True = dark) for the given text."""
    data = text.encode("utf-8")
    version = _choose_version(len(data), ec)
    stream_bits: list[int] = []
    for word in _interleave(_codewords(data, version, ec), version, ec):
        for i in range(7, -1, -1):
            stream_bits.append((word >> i) & 1)

    def build(m: int) -> _Grid:
        g = _Grid(version)
        g.draw_function(ec)
        g.place_data(stream_bits)
        g.apply_mask(m)
        g.draw_format(ec, m)
        g.draw_version()
        return g

    if mask is not None:
        return build(mask).mod
    best, best_score = None, None
    for m in range(8):
        g = build(m)
        s = g.penalty()
        if best_score is None or s < best_score:
            best, best_score = g, s
    return best.mod


def svg(text: str, ec: str = "M", quiet: int = 4, scale: int = 8) -> str:
    """Render the QR code for `text` as a standalone, crisp SVG string."""
    mat = matrix(text, ec)
    n = len(mat)
    dim = (n + 2 * quiet) * scale
    rects = []
    for r in range(n):
        for c in range(n):
            if mat[r][c]:
                x = (c + quiet) * scale
                y = (r + quiet) * scale
                rects.append(f'<rect x="{x}" y="{y}" width="{scale}" height="{scale}"/>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{dim}" height="{dim}" '
        f'viewBox="0 0 {dim} {dim}" shape-rendering="crispEdges">'
        f'<rect width="{dim}" height="{dim}" fill="#ffffff"/>'
        f'<g fill="#000000">{"".join(rects)}</g></svg>'
    )
