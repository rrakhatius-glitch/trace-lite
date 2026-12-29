"""Небольшой генератор PDF на стандартной библиотеке: текст, таблицы, закладки. Шрифт TrueType встраивается урезанным, текст можно искать и копировать.

Одинаковое содержание и одинаковый шрифт дают одинаковые байты: времени и случайных чисел внутри нет.
"""
from __future__ import annotations

import re
import struct
import zlib
from pathlib import Path

FONTS = (("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"), ("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/segoeuib.ttf"),
         ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"), ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
         ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"))
NEED = "Аяё₸→«»—№\u00a0"
W, H, SIDE, TOP, BOTTOM = 595.28, 841.89, 45.0, 52.0, 48.0
INK, SOFT, LINE, FILL, HEAD = (0.12, 0.14, 0.18), (0.42, 0.45, 0.50), (0.82, 0.85, 0.89), (0.93, 0.95, 0.97), (0.11, 0.23, 0.39)


class FontError(RuntimeError): pass


class Font:
    def __init__(self, path: str | Path):
        self.raw = b = Path(path).read_bytes(); n, = struct.unpack(">H", b[4:6]); self.tables = {}
        for k in range(n): tag, _, at, size = struct.unpack(">4s3I", b[12 + 16 * k:28 + 16 * k]); self.tables[tag] = b[at:at + size]
        if b"glyf" not in self.tables: raise FontError(f"{path}: нужен шрифт TrueType")
        self.em, = struct.unpack(">H", self.tables[b"head"][18:20]); long, = struct.unpack(">h", self.tables[b"head"][50:52]); self.count, = struct.unpack(">H", self.tables[b"maxp"][4:6]); t = self.tables[b"loca"]
        self.loca = struct.unpack(f">{self.count + 1}I", t[:4 * self.count + 4]) if long else [2 * v for v in struct.unpack(f">{self.count + 1}H", t[:2 * self.count + 2])]
        metrics, = struct.unpack(">H", self.tables[b"hhea"][34:36]); wide = struct.unpack(f">{2 * metrics}H", self.tables[b"hmtx"][:4 * metrics])[::2]; self.advance = [wide[min(g, metrics - 1)] * 1000 / self.em for g in range(self.count)]
        self.map, self.used = self._cmap(), {0: "\ufffd"}

    def _cmap(self) -> dict[int, int]:
        t = self.tables[b"cmap"]; n, = struct.unpack(">H", t[2:4]); out = {}
        for k in range(n):
            platform, _, at = struct.unpack(">HHI", t[4 + 8 * k:12 + 8 * k]); kind, = struct.unpack(">H", t[at:at + 2])
            if platform not in (0, 3) or kind != 4: continue
            segs = struct.unpack(">H", t[at + 6:at + 8])[0] // 2; read = lambda start, f="H": struct.unpack(f">{segs}{f}", t[start:start + 2 * segs])
            ends, starts, deltas, base = read(at + 14), read(at + 16 + 2 * segs), read(at + 16 + 4 * segs, "h"), at + 16 + 6 * segs; offs = read(base)
            for s, (a, z, d, o) in enumerate(zip(starts, ends, deltas, offs)):
                for c in range(a, z + 1):
                    if c == 0xFFFF: continue
                    if not o: g = (c + d) & 0xFFFF
                    else: p = base + 2 * s + o + 2 * (c - a); g = struct.unpack(">H", t[p:p + 2])[0] if p + 2 <= len(t) else 0; g = (g + d) & 0xFFFF if g else 0
                    if g: out.setdefault(c, g)
        return out

    def glyphs(self, text: str) -> list[int]:
        out = []
        for ch in text:
            g = self.map.get(ord(ch), 0); out.append(g)
            if g: self.used.setdefault(g, ch)
        return out

    def width(self, text: str, size: float) -> float: return sum(self.advance[self.map.get(ord(ch), 0)] for ch in text) * size / 1000

    def subset(self) -> bytes:
        """Номера знаков прежние, рисунки ненужных знаков выброшены."""
        glyf, keep, queue = self.tables[b"glyf"], set(), list(self.used)
        while queue:
            g = queue.pop()
            if g in keep: continue
            keep.add(g); d = glyf[self.loca[g]:self.loca[g + 1]]
            if len(d) >= 10 and struct.unpack(">h", d[:2])[0] < 0:                     # составной знак ссылается на другие
                p, more = 10, True
                while more:
                    flags, part = struct.unpack(">HH", d[p:p + 4]); queue.append(part); p += 4 + (4 if flags & 1 else 2) + (2 if flags & 8 else 4 if flags & 64 else 8 if flags & 128 else 0); more = bool(flags & 32)
        body, loca = b"", [0]
        for g in range(self.count):
            if g in keep: d = glyf[self.loca[g]:self.loca[g + 1]]; body += d + b"\0" * (-len(d) % 4)
            loca.append(len(body))
        head = bytearray(self.tables[b"head"]); head[8:12] = b"\0" * 4; head[50:52] = struct.pack(">h", 1); parts = {b"head": bytes(head), b"glyf": body, b"loca": struct.pack(f">{len(loca)}I", *loca)}
        for tag in (b"hhea", b"maxp", b"hmtx", b"cvt ", b"fpgm", b"prep"):
            if tag in self.tables: parts[tag] = self.tables[tag]
        n = len(parts); e = n.bit_length() - 1; at = 12 + 16 * n; index, data = struct.pack(">I4H", 0x10000, n, 16 << e, e, 16 * n - (16 << e)), b""
        for tag in sorted(parts): d = parts[tag]; padded = d + b"\0" * (-len(d) % 4); index += struct.pack(">4s3I", tag, sum(struct.unpack(f">{len(padded) // 4}I", padded)) & 0xFFFFFFFF, at + len(data), len(d)); data += padded
        return index + data


def fonts(pairs=FONTS) -> tuple[Font, Font]:
    for a, b in pairs:
        if Path(a).exists() and Path(b).exists():
            pair = Font(a), Font(b)
            if all(ord(ch) in f.map for f in pair for ch in NEED): return pair
    raise FontError("Не найден шрифт с кириллицей и знаком ₸ (Arial, Segoe UI, DejaVu Sans или Liberation Sans). PDF не создан.")


class Doc:
    """Поток текста сверху вниз. Строка таблицы и абзац целиком переносятся на новую страницу; делятся, только если выше страницы."""

    def __init__(self, title: str, footer: str):
        self.regular, self.bold = fonts(); self.title, self.footer, self.pages, self.marks = title, footer, [], []; self.page()

    def page(self): self.pages.append([]); self.y = H - TOP

    # --- рисование
    def put(self, x: float, y: float, text: str, size: float, bold=False, color=INK):
        if not text: return
        f = self.bold if bold else self.regular; codes = "".join(f"{g:04X}" for g in f.glyphs(text)); self.pages[-1].append(f"BT /F{2 if bold else 1} {size:g} Tf {' '.join(f'{v:g}' for v in color)} rg {x:.2f} {y:.2f} Td <{codes}> Tj ET")

    def box(self, x, y, w, h, color): self.pages[-1].append(f"{' '.join(f'{v:g}' for v in color)} rg {x:.2f} {y:.2f} {w:.2f} {h:.2f} re f")
    def rule(self, x, y, w, color=LINE, thick=0.5): self.box(x, y, w, thick, color)

    def wrap(self, text: str, width: float, size: float, bold=False) -> list[str]:
        """Перенос по словам; слово шире колонки делится по знакам, ничего не обрезается."""
        f, out = self.bold if bold else self.regular, []; text = re.sub(r"(?<=\d) (?=\d{3}(?!\d)|₸|%)", "\u00a0", text)       # сумма не рвётся между строками
        for part in text.split("\n"):
            line = ""
            for word in part.split(" "):
                new = f"{line} {word}" if line else word
                if f.width(new, size) <= width: line = new; continue
                if line: out.append(line)
                while f.width(word, size) > width:
                    k = next(k for k in range(len(word), 0, -1) if k == 1 or f.width(word[:k], size) <= width); cut = max((word.rfind(ch, 1, k) + 1 for ch in "_-→/"), default=0); k = cut if cut > k // 2 else k; out.append(word[:k]); word = word[k:]
                line = word
            out.append(line)
        return out

    def need(self, height: float):
        if self.y - height < BOTTOM and self.y < H - TOP: self.page()

    # --- блоки
    def heading(self, text: str, level: int = 1):
        size = (15, 12, 9.5)[level]; rows = self.wrap(text, W - 2 * SIDE, size, True); self.need(size * 1.4 * len(rows) + (110 if level < 2 else 95)); self.y -= (0, 12, 6)[level]
        if level < 2: self.marks.append((text, len(self.pages) - 1, self.y))
        for r in rows: self.y -= size * 1.3; self.put(SIDE, self.y, r, size, True, HEAD)
        if level == 1: self.rule(SIDE, self.y - 5, W - 2 * SIDE, HEAD, 0.8); self.y -= 5
        self.y -= 5

    def cells(self, rows: list[tuple[str, float, bool, tuple]], width: float) -> list[tuple[str, float, bool, tuple]]:
        return [(line, size, bold, color) for text, size, bold, color in rows for line in self.wrap(text, width, size, bold)]

    def row(self, columns: list[tuple[float, float, list]], pad: float = 3.5, fill=None, line=True, again=None):
        """columns — (x, ширина, подготовленные строки)."""
        todo = [c[2] for c in columns]; high = lambda rows: sum(s * 1.32 for _, s, _, _ in rows); self.need(min(max(map(high, todo)) + 2 * pad, H - TOP - BOTTOM - 40)) if again is None else None
        if again and self.y - max(map(high, todo)) - 2 * pad < BOTTOM and max(map(high, todo)) + 2 * pad < H - TOP - BOTTOM - 40: self.page(); again()
        while True:
            room, now, left = self.y - BOTTOM - 2 * pad, [], []
            for rows in todo:
                k, used = 0, 0.0
                while k < len(rows) and used + rows[k][1] * 1.32 <= room: used += rows[k][1] * 1.32; k += 1
                now.append(rows[:k]); left.append(rows[k:])
            height = max(map(high, now)) + 2 * pad
            if fill: self.box(SIDE, self.y - height, W - 2 * SIDE, height, fill)
            for (x, _, _), rows in zip(columns, now):
                y = self.y - pad
                for text, size, bold, color in rows: y -= size * 1.32; self.put(x, y + size * 0.28, text, size, bold, color)
            self.y -= height
            if line: self.rule(SIDE, self.y, W - 2 * SIDE)
            if not any(left): return
            todo = left; self.page(); again and again()

    def table(self, header: list[str], shares: list[float], rows: list[list[list]], size: float = 8):
        """Ячейка — список (текст, размер, жирный, цвет). Заголовок повторяется на каждой странице."""
        total, x, cols = sum(shares), SIDE, []
        for s in shares: w = (W - 2 * SIDE) * s / total; cols.append((x + 4, w - 8)); x += w
        def top(): self.row([(x, w, self.cells([(t, size - 0.5, True, HEAD)], w)) for (x, w), t in zip(cols, header)], fill=FILL)
        first = max(sum(s * 1.32 for _, s, _, _ in self.cells(cell, w)) for (_, w), cell in zip(cols, rows[0])) if rows else 0; self.need(min(first, 300) + size * 3.2 + 8); top()       # заголовок не остаётся внизу страницы один
        for r in rows: self.row([(x, w, self.cells(cell, w)) for (x, w), cell in zip(cols, r)], again=top)
        self.y -= 7

    # --- файл
    def save(self) -> bytes:
        objects: list[bytes] = []; total = len(self.pages)
        def add(body) -> int: objects.append(body if isinstance(body, bytes) else body.encode("latin-1")); return len(objects)
        def stream(data: bytes, extra="") -> bytes: z = zlib.compress(data, 9); return f"<< /Length {len(z)} /Filter /FlateDecode{extra} >>\nstream\n".encode() + z + b"\nendstream"
        def utf(s: str) -> str: return "<FEFF" + s.encode("utf-16-be").hex().upper() + ">"
        for k in range(total):
            self.pages.append(self.pages[k]); self.rule(SIDE, BOTTOM - 12, W - 2 * SIDE); self.put(SIDE, BOTTOM - 23, self.footer, 7, color=SOFT); t = f"стр. {k + 1} из {total}"; self.put(W - SIDE - self.regular.width(t, 7), BOTTOM - 23, t, 7, color=SOFT); self.pages.pop()
        catalog, tree = add(""), add(""); refs = []
        for f, name in ((self.regular, "AAAAAA+Report"), (self.bold, "AAAAAB+Report-Bold")):
            sub = f.subset(); file = add(stream(sub, f" /Length1 {len(sub)}")); h, hh = f.tables[b"head"], f.tables[b"hhea"]; box = [v * 1000 // f.em for v in struct.unpack(">4h", h[36:44])]; up, down = (v * 1000 // f.em for v in struct.unpack(">2h", hh[4:8]))
            desc = add(f"<< /Type /FontDescriptor /FontName /{name} /Flags 32 /FontBBox [{' '.join(map(str, box))}] /ItalicAngle 0 /Ascent {up} /Descent {down} /CapHeight {up} /StemV {120 if f is self.bold else 80} /FontFile2 {file} 0 R >>")
            wide = " ".join(f"{g} [{f.advance[g]:.1f}]" for g in sorted(f.used)); cid = add(f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /{name} /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /FontDescriptor {desc} 0 R /DW 0 /W [{wide}] /CIDToGIDMap /Identity >>")
            pairs = sorted(f.used.items()); chunks = "".join(f"{len(p)} beginbfchar\n" + "".join(f"<{g:04X}> <{ch.encode('utf-16-be').hex().upper()}>\n" for g, ch in p) + "endbfchar\n" for p in (pairs[i:i + 100] for i in range(0, len(pairs), 100)))
            uni = add(stream(("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /U def /CMapType 2 def 1 begincodespacerange <0000> <FFFF> endcodespacerange\n" + chunks + "endcmap end end").encode()))
            refs.append(add(f"<< /Type /Font /Subtype /Type0 /BaseFont /{name} /Encoding /Identity-H /DescendantFonts [{cid} 0 R] /ToUnicode {uni} 0 R >>"))
        kids = []
        for p in self.pages: c = add(stream("\n".join(p).encode())); kids.append(add(f"<< /Type /Page /Parent {tree} 0 R /MediaBox [0 0 {W} {H}] /Resources << /Font << /F1 {refs[0]} 0 R /F2 {refs[1]} 0 R >> >> /Contents {c} 0 R >>"))
        root = add(""); first = len(objects) + 1
        for k, (t, page, y) in enumerate(self.marks): add(f"<< /Title {utf(t)} /Parent {root} 0 R /Dest [{kids[page]} 0 R /XYZ 0 {y:.0f} 0]" + (f" /Prev {first + k - 1} 0 R" if k else "") + (f" /Next {first + k + 1} 0 R" if k + 1 < len(self.marks) else "") + " >>")
        info = add(f"<< /Title {utf(self.title)} /Producer (TRACE Lite) >>")
        objects[root - 1] = f"<< /Type /Outlines /First {first} 0 R /Last {first + len(self.marks) - 1} 0 R /Count {len(self.marks)} >>".encode()
        objects[tree - 1] = f"<< /Type /Pages /Count {total} /Kids [{' '.join(f'{k} 0 R' for k in kids)}] >>".encode()
        objects[catalog - 1] = f"<< /Type /Catalog /Pages {tree} 0 R /Outlines {root} 0 R /PageMode /UseOutlines /Lang (ru-RU) /ViewerPreferences << /DisplayDocTitle true >> >>".encode()
        out, at = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"), []
        for k, body in enumerate(objects, 1): at.append(len(out)); out += f"{k} 0 obj\n".encode() + body + b"\nendobj\n"
        start = len(out); out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{a:010d} 00000 n \n".encode() for a in at) + f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R /Info {info} 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()
        return bytes(out)


def text_of(data: bytes) -> list[list[tuple[float, float, float, str]]]:
    """Прочитать свой же PDF обратно: по страницам (x, y, ширина, текст). Нужно, чтобы проверить готовый файл, а не намерение."""
    streams = [zlib.decompress(m) for m in re.findall(rb"/FlateDecode[^>]*>>\nstream\n(.*?)\nendstream", data, re.S)]
    maps = [{int(a, 16): bytes.fromhex(b.decode()).decode("utf-16-be") for a, b in re.findall(rb"<([0-9A-F]{4})> <([0-9A-F]+)>\n", s)} for s in streams if b"begincmap" in s]
    wides = [{int(g): float(v) for g, v in re.findall(rb"(\d+) \[([\d.]+)\]", w)} for w in re.findall(rb"/W \[(.*?)\] /CIDToGIDMap", data)]; pages = []
    for s in streams:
        if b"begincmap" in s or b" Tj ET" not in s: continue
        rows = []
        for f, size, x, y, codes in re.findall(rb"BT /F(\d) ([\d.]+) Tf .*? rg ([\d.-]+) ([\d.-]+) Td <([0-9A-F]+)> Tj ET", s):
            g = [int(codes[i:i + 4], 16) for i in range(0, len(codes), 4)]; k = int(f) - 1; rows.append((float(x), float(y), sum(wides[k][v] for v in g) * float(size) / 1000, "".join(maps[k][v] for v in g)))
        pages.append(rows)
    return pages
