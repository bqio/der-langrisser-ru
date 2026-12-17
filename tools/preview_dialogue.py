"""Prepare a separate Mesen ROM and controller-driven dialogue inspector."""
from pathlib import Path
from collections import Counter, defaultdict
import re
import struct
import subprocess
import argparse

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
DATA = BUILD / "work/build"
TABLE = 0x120000
RES = BUILD / "work/resources"


def speakers():
    # Commands 02 (say) and 1D (prompt) share a six-byte prefix.
    # Scan the code section, excluding triggers and pointer tables.
    options = defaultdict(list)
    pairs = Counter()
    asm = (RES / "asm/decomp.asm").read_text(encoding="utf8")
    for bank, path in re.findall(r'ev(\d+):\s+incbin resources/([^\s]+)', asm):
        n = int(bank)
        data = (RES / path).read_bytes()
        start = int.from_bytes(data[10:12], "little") + 2
        for pos in range(start, len(data)-5):
            op, unit, target, face, flag, entry = data[pos:pos+6]
            if (op not in (2, 0x1d) or flag > 1 or not entry or unit >= 0xf0
                    or not target or (not unit and face and target < 0xf0)):
                continue
            pair = unit, face
            pairs[pair] += 1
            options[n, entry].append((pos, pair))
    result = {}
    for (n, entry), candidates in options.items():
        # Reject accidental matches inside operands when an adjacent line
        # or a recurring character/portrait pair identifies the command.
        def score(item):
            pos, pair = item
            nearby = sum(any(6 <= (other-pos)*step <= 16
                             for other, _ in options.get((n, entry+step), ()))
                         for step in (-1, 1))
            return nearby, pairs[pair]
        best = max(candidates, key=score)[1]
        variants = [best]
        for _, pair in candidates:
            if pair not in variants and (pair[0] == best[0] or
                    0x2f <= best[0] <= 0x38 and 0x2f <= pair[0] <= 0x38):
                variants.append(pair)
        result[n, entry] = variants
    return result


def starts(data):
    pos = 0
    while pos < len(data):
        start = pos
        while data[pos]:
            pos += 2 if data[pos] == 0x9f else 1
        if pos > start:
            yield start, 1 + data.count(b"\x06\x07", start, pos)
        else:
            yield None
        pos += 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--play", action="store_true")
    args = parser.parse_args()
    source = BUILD / "Der-Langrisser-RU.sfc"
    rom = bytearray(source.read_bytes())
    if not (BUILD / "dialogue.state").is_file():
        parser.error("Missing build/dialogue.state")
    lines = [f'local dir = [=[{BUILD.as_posix()}/]=]', 'local banks = {']
    actors = speakers()
    end = 0
    for n in range(94):
        index = TABLE + 3*n
        base = int.from_bytes(rom[index:index+3], "little")
        data = (DATA / f"sc{n:02}.bin").read_bytes()
        if not data:
            continue
        if rom[TABLE+base:TABLE+base+len(data)] != data:
            parser.error("ROM differs from compiled scripts. Rebuild first.")
        end = max(end, TABLE+base+len(data))
        items = []
        for i, item in enumerate(starts(data), 1):
            if item is None:
                continue
            cast = actors.get((n, i), [(0, 0)])
            ids = ",".join(f"{unit},{face}" for unit, face in cast)
            items.append(f"{{{i},{base+item[0]},{item[1]},{ids}}}")
        if items:
            lines.append(f"  {{id={n}, entries={{" + ",".join(items) + "}},")
    # Render short labels with the dialogue font, in spare debug ROM space.
    alphabet = "".join(map(chr, range(0x410, 0x450))) + "Ёё"
    codes = {char: 0xa0+i for i, char in enumerate(alphabet)}
    codes[" "] = 0x5c
    for n, name in enumerate(("text8ce", "text8ne"), 94):
        labels = (ROOT / "ru" / (name+".txt")).read_text(encoding="utf8").splitlines()
        items = []
        for i, label in enumerate(labels, 1):
            if not label.strip():
                continue
            data = bytes(codes[c] for c in label.strip()) + b"\0"
            if end+len(data) > 0x2e0000 or any(rom[end:end+len(data)]):
                parser.error("No free debug ROM space for labels")
            items.append(f"{{{i},{end-TABLE},1,0,0}}")
            rom[end:end+len(data)] = data
            end += len(data)
        lines.append(f"  {{id={n}, entries={{" + ",".join(items) + "}},")
    lines.append("}")
    lines.append(Path(__file__).with_suffix(".lua").read_text(encoding="utf8"))
    script = BUILD / "Dialogue-Debug.lua"
    script.write_text("\n".join(lines), encoding="utf8")
    dst = BUILD / "Dialogue-Debug.sfc"
    checksum = sum(rom) & 0xffff
    struct.pack_into("<HH", rom, 0x7fdc, checksum ^ 0xffff, checksum)
    dst.write_bytes(rom)
    print(script)
    if args.play:
        subprocess.Popen([str(ROOT / "tools/mesen/Mesen.exe"), str(dst), str(script)], cwd=ROOT)


if __name__ == "__main__":
    main()
