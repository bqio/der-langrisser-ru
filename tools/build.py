"""Build the Russian ROM and BPS patch using the Windows toolchain."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
from urllib.error import URLError
from urllib.request import urlopen
from zipfile import ZipFile
import zlib

from full_text import (MENU_LABELS, encode_labels, fit_script, font_widths,
                       install_scripts, verify_labels, verify_scripts)


ROOT = Path(__file__).resolve().parents[1]
TRANSLATIONS = ROOT / "ru"
SOURCE_REVISION = "29ebc672e345cfcfc5e23be4a1c54ec8bd5747b8"
SOURCE_URL = f"https://codeload.github.com/cualquiercosa327/derlangrisser/zip/{SOURCE_REVISION}"
REV1_MD5 = "91d62c4cb790fc2fb38b10b68616e228"
BASELINE_MD5 = "7d696baa7535458b74e385a668785630"
ALPHABET = "".join(map(chr, range(0x410, 0x450))) + "Ёё"
COMMANDS = (
    (0x40, 4, "Ход"),
    (0x44, 5, "Атака"),
    (0x49, 4, "Магия"),
    (0x4D, 6, "Призыв"),
    (0x53, 5, "Лечить"),
    (0x58, 5, "Приказ"),
)
FONT_ADDRESS = 0x2E0000  # LoROM $5C:8000
DIALOGUE_TOP_PADDING = 1
DEFAULT_NAME = "Элвин"
FIXED_CLASS_CYRILLIC = 0x9E
NAME_KEYS = ("АБВГДЕ1234", "ЁЖЗИЙК5678", "ЛМНОПР90-.", "СТУФХЦ',!?",
             "ЧШЩЪЫЬ:;/&", "ЭЮЯ()+*=#@")
NAME_SYMBOLS = "".join(char for row in NAME_KEYS for char in row if char not in ALPHABET)
NAME_SYMBOL_SHORT = 0x50 - len(NAME_SYMBOLS)
NAME_SYMBOL_DIALOGUE = 0xA0 + len(ALPHABET)
KEYBOARD_FIRST_TILE = 0x130
KEYBOARD_ACCENTS = {
    "Ё": ("Е", {(2, 6), (4, 6)}),
    "Й": ("И", {(1, 5), (4, 5), (2, 6), (3, 6)}),
}
KEYBOARD_LABELS = ((1, "SELECT"), (6, "Вперёд"), (8, "Назад"), (10, "Готово"))
KEYBOARD_TILE_COUNT = sum(map(len, NAME_KEYS)) + len(KEYBOARD_ACCENTS) + 4 * len(KEYBOARD_LABELS)
# The name renderer alternates between VRAM word offsets $0c00 and $0e00 from BG3.
NAME_FIELD_FIRST_TILE = 0x180


def fixed_glyphs(path, height, characters):
    codepoints = set(map(ord, characters))
    glyphs = {}
    for block in path.read_text(encoding="ascii").split("STARTCHAR ")[1:]:
        _, _, metadata = block.partition("\n")
        encoding = int(re.search(r"^ENCODING (-?\d+)", metadata, re.M)[1])
        if encoding not in codepoints:
            continue
        rows = metadata.split("BITMAP\n")[1].splitlines()[:height]
        glyphs[chr(encoding)] = {(x, y) for y, row in enumerate(rows)
                                for x in range(8) if int(row, 16) & (0x80 >> x)}
    if missing := set(characters) - glyphs.keys():
        raise ValueError(f"Missing glyphs in {path}: {sorted(missing)}")
    return glyphs


def tiles(points, width, height, ink=1, outline_enabled=True):
    outline = {(x + dx, y + dy) for x, y in points
               for dx, dy in ((0, 1), (1, 0), (0, -1), (-1, 0))} - points
    result = bytearray()
    for tile in range(0, width, 8):
        for y in range(height):
            foreground = sum(0x80 >> x for x in range(8) if (tile + x, y) in points)
            shadow = (sum(0x80 >> x for x in range(8) if (tile + x, y) in outline)
                      if outline_enabled else 0)
            result.extend((shadow | (foreground if ink & 1 else 0),
                           shadow | (foreground if ink & 2 else 0)))
    return result


def write_shared_font_labels(stage):
    path = stage / "build/m000.bin"
    font = bytearray(path.read_bytes())
    if font[:3] != b"\x00\x10\x08" or len(font) != 3 + 4 * 0x400:
        raise ValueError("Unexpected layout of the shared 8x8 font")
    labels = (
        (range(0x30, 0x34), "Радиус", 1, None),
        (range(0x34, 0x38), "Бонус", 1, None),
        ((0x8A, 0x8B), "ХОД", 2, None),
        ((0x9A, 0x9B, 0x9C, 0x8D, 0x9D, 0x8C, 0x9E, 0x9F), "СЦЕНАРИЙ", 2, 6),
    )
    glyphs = fixed_glyphs(ROOT / "assets/fixed-5x7.bdf", 7,
                          "".join(label for _, label, _, _ in labels))
    # The source Й blends the breve into the letter at this size.
    short_i = (".#.#.", "..#..", "#...#", "#..##", "#.#.#", "##..#", "#...#")
    glyphs["Й"] = {(x, y) for y, row in enumerate(short_i)
                   for x, pixel in enumerate(row) if pixel == "#"}
    for slots, label, ink, pitch in labels:
        width = len(slots) * 8
        points = set()
        column = 1
        for index, char in enumerate(label):
            left = min(x for x, _ in glyphs[char])
            right = max(x for x, _ in glyphs[char])
            glyph_width = right - left + 1
            top = 0
            if pitch is not None:
                column = (width - len(label) * pitch) // 2 + index * pitch
                column += (pitch - glyph_width) // 2
                # Leave room above the aligned capitals for the breve.
                top = int(char != "Й")
            points.update((column + x - left, top + y) for x, y in glyphs[char])
            column += glyph_width + 1
        if any(x >= width or y >= 8 for x, y in points):
            raise ValueError(f"Shared font label exceeds its tiles: {label}")
        bitmap = tiles(points, width, 8, ink=ink, outline_enabled=(ink == 1))
        for index, tile in enumerate(slots):
            # bdconv groups even and odd tiles and stores their two planes separately.
            offset = 3 + (tile % 2) * 0x800 + (tile // 2) * 8
            rows = bitmap[index * 16:(index + 1) * 16]
            font[offset:offset + 8] = rows[::2]
            font[offset + 0x400:offset + 0x408] = rows[1::2]
    path.write_bytes(font)

    source = stage / "resources/asm/text_a.asm"
    text = source.read_text(encoding="ascii")
    text += """
; Center the two Turn tiles between blanks. The original R and N slots
; are shared with Scenario and now hold the Cyrillic letters for that label.
org $02b94e : lda #$00
org $02b958 : lda #$8a
org $02b962 : lda #$8b
org $02b96c : lda #$00
"""
    source.write_text(text, encoding="ascii")


def compact_dialogue_glyph(points):
    # Merge the closest pair of rows in the body. Preserve accents and the baseline.
    rows = [{x for x in range(8) if (x, y) in points} for y in range(13)]
    merge = min(range(5, 10), key=lambda y: (len(rows[y] ^ rows[y + 1]), abs(y - 7)))
    return {(x + 1, y + (y <= merge)) for x, y in points}


def pad_dialogue_font(font):
    # The width table is followed by two 8x16 halves per glyph, two bytes per row.
    widths_size = 128
    half_size = 32
    padding = bytes(DIALOGUE_TOP_PADDING * 2)
    if len(font) < widths_size or (len(font) - widths_size) % (2 * half_size):
        raise ValueError("Unexpected dialogue font layout")
    padded = bytearray(font)
    for start in range(widths_size, len(font), half_size):
        end = start + half_size
        if any(font[end - len(padding):end]):
            raise ValueError("Dialogue padding would clip a glyph")
        padded[start:end] = padding + font[start:end - len(padding)]
    return padded


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Expected one occurrence of {old!r} in upstream source")
    return text.replace(old, new, 1)


def replace_script_prefix(script, localized, *, complete=False):
    original = script.read_bytes()
    entries = list(re.finditer(rb"\{end\}[ \t\r\n]*", original))
    replacement = localized.strip().split("{end}")
    if replacement.pop().strip() or not 0 < len(replacement) <= len(entries):
        raise ValueError(f"{script.name}: invalid translated message count")
    if complete and len(replacement) != len(entries):
        raise ValueError(f"{script.name}: expected {len(entries)} messages, got {len(replacement)}")

    start = 0
    for index, text in enumerate(replacement, start=1):
        end = entries[index - 1].end()
        original_tags = re.findall(rb"\{[^}]+\}", original[start:entries[index - 1].start()])
        new_tags = re.findall(rb"\{[^}]+\}", text.encode("cp1251"))
        if original_tags != new_tags:
            raise ValueError(f"{script.name}:{index}: control tags differ: {original_tags} vs {new_tags}")
        start = end
    encoded = (localized.strip() + "\n\n").replace("\n", "\r\n").encode("cp1251")
    script.write_bytes(encoded + original[start:])


def prepare_dialogue(stage):
    scripts = stage / "resources/scripts/en"
    opening = (TRANSLATIONS / "sc08-opening.txt").read_text(encoding="utf-8").strip()
    rest = (TRANSLATIONS / "sc08-rest.tsv").read_text(encoding="utf-8")
    messages = [opening]
    for number, row in enumerate(rest.splitlines(), start=opening.count("{end}") + 1):
        identifier, message = row.split("\t", 1)
        if identifier != str(number) or not message.strip():
            raise ValueError(f"sc08-rest.tsv: expected message {number}")
        messages.append(message.replace("{07} ", "{07}\n") + "{end}")
    replace_script_prefix(scripts / "sc08.txt", "\n\n".join(messages), complete=True)
    prologue = (TRANSLATIONS / "sc03-prologue.txt").read_text(encoding="utf-8")
    prologue_script = scripts / "sc03.txt"
    # The map card already prints the scenario number before this heading.
    prologue_script.write_bytes(replace_once(
        prologue_script.read_bytes(),
        b"{skip 65}{font4}Scenario {03}\r\n{font4}{skip 71}P{font0}rologue{06}{07}",
        b"{font4}\r\n{font4}{skip 75}P{font0}rologue{06}{07}",
    ))
    replace_script_prefix(prologue_script, prologue)

    source = stage / "toolchain/custom/text12i.c"
    text = source.read_text(encoding="ascii")
    glyph_count = len(ALPHABET) + len(NAME_SYMBOLS)
    font_bank_size = 128 + 64 * glyph_count
    text = replace_once(text, "byte  write_buffer[4096];",
                        f"byte russian_widths[{glyph_count}];\nbyte  write_buffer[4096];")
    text = replace_once(text, "write_buffer[4096]", "write_buffer[16384]")
    text = replace_once(text, "#define insertbyte(__x)", f"""static byte glyph_width(byte code, byte fontset)
{{
    if (code >= 0xa0 && code < 0x{0xA0 + glyph_count:02x})
        return russian_widths[code - 0xa0];
    if (code >= 0x0a && code < 0x80)
        return len_tbl[(fontset - 0x90) * 128 + lookup_table[code - 0x0a]];
    return 0;
}}

#define insertbyte(__x)""")
    text = replace_once(text, """if (x >= 0x0a && x < 0x80)
                line_pixel_pos += len_tbl[(fontset - 0x90) * 128 + lookup_table[x - 0x0a]];""",
                        "line_pixel_pos += glyph_width(x, fontset);")
    text = replace_once(text, """if (x >= 0x0a && x < 0x80)
                    line_pixel_pos_b +=
                        len_tbl[(fontset - 0x90) * 128 +
                        lookup_table[x - 0x0a]];""",
                        "line_pixel_pos_b += glyph_width(x, fontset);")
    text = replace_once(text, 'tbl = fopen("build/fontv0.bin", "rb");', '''tbl = fopen("build/font-ru.bin", "rb");
    if (!tbl || fread(russian_widths, 1, sizeof russian_widths, tbl) != sizeof russian_widths)
        return 1;
    fclose(tbl);

    tbl = fopen("build/fontv0.bin", "rb");''')
    text = replace_once(text, "if (x >= 'A' && x <= 'Z')\n                        write_byte", """if (x != 0xff || !feof(in)) {
                        if (x >= 0xc0)
                            write_byte(x - 0xc0 + 0xa0);
                        else if (x == 0xa8)
                            write_byte(0xe0);
                        else if (x == 0xb8)
                            write_byte(0xe1);
                    }
                    if (x >= 'A' && x <= 'Z')
                        write_byte""")
    source.write_text(text, encoding="ascii")

    source = stage / "resources/asm/font12.asm"
    text = source.read_text(encoding="ascii")
    text = replace_once(text, "loadpc build/dl.xpc", """!compact_card = $7fff24

org $038563 : jsl draw_compact_card

org $5c8000
ru_widths: incbin build/font-ru.bin

loadpc build/dl.xpc

; The window builder renders the card text before returning.
draw_compact_card:
  php : sep #$20 : pha
  lda #$01 : sta !compact_card
  pla : plp
  jsl $048b44
  php : sep #$20 : pha
  lda #$00 : sta !compact_card
  pla : plp : rtl

; Font-read offsets for the independent Cyrillic glyphs are below $8000.
read_font0() {
  cpx #$8000 : bcs +
  lda ru_widths,x : rts
+ lda $5f0000,x : rts
}
read_font1() {
  cpx #$8000 : bcs +
  lda ru_widths+1,x : rts
+ lda $5f0001,x : rts
}
read_font32() {
  cpx #$8000 : bcs +
  lda ru_widths+32,x : rts
+ lda $5f0020,x : rts
}
read_font33() {
  cpx #$8000 : bcs +
  lda ru_widths+33,x : rts
+ lda $5f0021,x : rts
}""")
    definition = "!font_ptr  = $7fff20"
    text = replace_once(text, definition, definition + "\n!glyph_ptr = $7fff22")
    text = replace_once(text, """cmp #$000a : bcs + : jmp .end
+   sec : sbc #$000a : tax
    lda lookup_table,x : and #$00ff
    pha
      clc : adc !font_ptr : sec : sbc #$0080 : tax
      lda $5f0000,x : and #$00ff : sta !chr_len
    pla
    asl #6 : tay""", f"""cmp #$000a : bcs + : jmp .end
+   cmp #$00a0 : bcc .latin
    cmp #${0xA0 + glyph_count:04x} : bcs .latin
    sec : sbc #$00a0 : tax
    lda ru_widths,x : and #$00ff : tay
    lda !compact_card : and #$00ff : beq .store_width
    dey
  .store_width
    tya : sta !chr_len
    lda !font_ptr
    cmp.w #fontvwf1+$0080 : beq .green
    cmp.w #fontvwf5+$0080 : beq .green
    cmp.w #fontvwf2+$0080 : beq .plain
    lda #$0080 : bra .russian_font
  .green
    lda #${0x80 + font_bank_size:04x} : bra .russian_font
  .plain
    lda #${0x80 + 2 * font_bank_size:04x}
  .russian_font
    sta !glyph_ptr
    txa : bra .draw_glyph
  .latin
    sec : sbc #$000a : tax
    lda lookup_table,x : and #$00ff
    pha
      lda !font_ptr : sta !glyph_ptr
    pla : pha
      clc : adc !glyph_ptr : sec : sbc #$0080 : tax
      lda $5f0000,x : and #$00ff : sta !chr_len
    pla
  .draw_glyph
    asl #6 : tay""")
    for suffix, name in (("00", "0"), ("01", "1"), ("20", "32"), ("21", "33")):
        text = replace_once(text, f"adc !font_ptr : tax\n      lda $5f00{suffix},x",
                            f"adc !glyph_ptr : tax\n      jsr read_font{name}")
    source.write_text(text, encoding="ascii")


def write_fonts(stage):
    output = stage / "build"
    characters = ALPHABET + NAME_SYMBOLS
    large = fixed_glyphs(ROOT / "assets/fixed-6x13.bdf", 13, characters)
    small = fixed_glyphs(ROOT / "assets/fixed-5x7.bdf", 7, characters + "SELECT")
    # The original 5x7 font gives capital Е and Ё the same bitmap.
    small["Ё"] = {(x, y) for y, row in enumerate((".#.#", "", "####", "#",
                                                  "###", "#", "####"))
                  for x, pixel in enumerate(row) if pixel == "#"}
    glyphs = {}
    widths = []
    for char in characters:
        points = compact_dialogue_glyph(large[char]) if char in ALPHABET else large[char]
        left = min(x for x, _ in points)
        aligned = {(x - left + 1, y) for x, y in points}
        glyphs[char] = aligned
        widths.append(min(7, max(4, max(x for x, _ in aligned) + 2)))
    banks = []
    for ink, outline_enabled in ((1, True), (2, True), (1, False)):
        packed = bytearray(widths).ljust(128, b"\0")
        for char in characters:
            packed.extend(tiles(glyphs[char], 16, 16, ink, outline_enabled))
        padded = pad_dialogue_font(packed)
        if len(padded) != 128 + 64 * len(characters):
            raise ValueError("Unexpected Russian font bank size")
        banks.append(padded)
    (output / "font-ru.bin").write_bytes(b"".join(banks))
    for bank in range(6):
        path = output / f"fontv{bank}.bin"
        path.write_bytes(pad_dialogue_font(path.read_bytes()))

    menu_path = output / "font16.bin"
    menu = bytearray(menu_path.read_bytes())
    forms = large | {" ": set(), ".": {(0, 10)}}
    for first, count, label in COMMANDS + MENU_LABELS:
        pitch = 6 if len(label) * 6 <= count * 8 else 5
        points = {(i * pitch + x + 1, y) for i, char in enumerate(label)
                  for x, y in forms[char]}
        if any(x >= count * 8 for x, _ in points):
            raise ValueError(f"Menu label exceeds its tiles: {label}")
        menu[first * 32:(first + count) * 32] = tiles(points, count * 8, 16)
    menu_path.write_bytes(menu)

    small_path = output / "font8vwf.bin"
    atlas = bytearray(small_path.read_bytes())
    small_widths = {}
    for glyph, char in enumerate(characters, 55):
        left = min(x for x, _ in small[char])
        points = {(x - left + 1, y) for x, y in small[char]}
        small_widths[char] = max(4, max(x for x, _ in points) + 1)
        atlas[glyph * 16:(glyph + 1) * 16] = tiles(points, 8, 8)
    small_path.write_bytes(atlas)

    source = stage / "resources/asm/font8.asm"
    text = source.read_text(encoding="ascii")
    text = replace_once(text, "\nfonttable_raw:",
                        "\n  db " + ",".join(f"${width:02x}" for width in small_widths.values())
                        + "\n\nfonttable_raw:")
    first_symbol_glyph = 55 + len(ALPHABET)
    text = replace_once(text, """convert_char() {
  php : sep #$20
  cmp #$a7""", f"""convert_char() {{
  php : sep #$20
  cmp #$50 : bcc .below_letters
  cmp #$92 : bcs .legacy
  sec : sbc #$19 : rep #$20 : plp : rts
.below_letters
  cmp #${NAME_SYMBOL_SHORT:02x} : bcc .legacy
  clc : adc #${first_symbol_glyph - NAME_SYMBOL_SHORT:02x} : rep #$20 : plp : rts
.legacy
  cmp #$a7""")
    source.write_text(text, encoding="ascii")

    prepare_fixed_class_labels(stage)
    prepare_name_keyboard(stage, small)
    return small_widths


def prepare_fixed_class_labels(stage):
    """Keep the legacy class table and mark the translated Pirate entries."""
    build = stage / "build"
    labels = (build / "text8ce.bin").read_bytes()
    pointers = (build / "text8ce.ptr").read_bytes()
    originals = (stage / "resources/scripts/text8ce.txt").read_text().splitlines()
    translations = (TRANSLATIONS / "text8ce.txt").read_text(encoding="utf-8").splitlines()
    entries = labels.split(b"\xff")[:-1]
    for index, (original, translated) in enumerate(zip(originals, translations, strict=True)):
        if original == "Pirate":
            entries[index] = bytes((FIXED_CLASS_CYRILLIC,)) + bytes(
                0x20 if char == " " else 0x50 + ALPHABET.index(char) for char in translated
            )
    if not any(entry.startswith(bytes((FIXED_CLASS_CYRILLIC,))) for entry in entries):
        raise ValueError("Missing translated Pirate class entries")

    content = bytearray()
    fixed_pointers = bytearray()
    for entry in entries:
        fixed_pointers.extend(struct.pack("<H", 0x8200 + len(content)))
        content.extend(entry + b"\xff")
    if len(fixed_pointers) != len(pointers) or len(content) > 0x7E00:
        raise ValueError("The status card class table does not fit in its ROM bank")
    (build / "text8ce-fixed.bin").write_bytes(fixed_pointers.ljust(0x200, b"\0") + content)
    source = stage / "resources/asm/text_a.asm"
    text = source.read_text(encoding="ascii")
    text = replace_once(text, """org $01fb68 : dl classes
org $01fb70 : db classes>>16""", """org $01fb68 : dl fixed_classes
org $01fb70 : db fixed_classes>>16""")
    text = replace_once(text, "org $5e8000", """org $5d8000
fixed_classes: incbin build/text8ce-fixed.bin

org $5e8000""")
    source.write_text(text, encoding="ascii")


def prepare_save_windows(stage):
    source = stage / "resources/asm/window.asm"
    text = source.read_text(encoding="ascii")
    for address, old, new in (
        ("03ba36", "0a", "0c"), ("03ba18", "0a", "0c"),
        ("03bb53", "0d", "0a"), ("03bb5b", "06", "0c"), ("03bb47", "06", "0c"),
    ):
        text = replace_once(text, f"org ${address} : lda #${old}",
                            f"org ${address} : lda #${new}")
    source.write_text(text, encoding="ascii")


def inset_prologue(stage):
    path = stage / "resources/scripts/en/sc03.txt"
    intro, ending = path.read_bytes().split(b"{end}", 1)
    heading, body = intro.decode("cp1251").split("{06}{07}\r\n", 1)
    compiler = (stage / "toolchain/custom/text12i.c").read_text(encoding="ascii")
    fonts = font_widths(stage / "build", compiler)
    inset = "\n".join("{skip 8}" + line for line in body.splitlines() if line)
    # The window is 192 pixels wide. Each row starts and ends at least 8px in.
    fit_script(inset, fonts, 184, keep_rows=True)
    formatted = heading + "{06}{07}\r\n" + inset.replace("\n", "\r\n") + "\r\n{end}"
    path.write_bytes(formatted.encode("cp1251") + ending)


def prepare_name_keyboard(stage, glyphs):
    build = stage / "build"
    source = stage / "resources/asm/name.asm"
    text = source.read_text(encoding="ascii")
    letters = [char for row in NAME_KEYS for char in row if char in ALPHABET]
    if sorted(letters) != sorted(ALPHABET[:32] + "Ё"):
        raise ValueError("The keyboard must contain every Russian letter exactly once")
    if any(len(row) != 10 for row in NAME_KEYS) or len(set(NAME_SYMBOLS)) != len(NAME_SYMBOLS):
        raise ValueError("Each keyboard cell must have a distinct key")

    codes = {char: 0x50 + index for index, char in enumerate(ALPHABET)}
    codes.update({char: NAME_SYMBOL_SHORT + index for index, char in enumerate(NAME_SYMBOLS)})
    keycodes = []
    keymap = [bytearray(26) for _ in range(18)]
    graphics = bytearray()
    lowercase_graphics = bytearray()
    first_tile = KEYBOARD_FIRST_TILE & 0xFF
    phi_rows = ("..#..", ".###.", "#.#.#", "#.#.#", ".###.", "..#..")
    key_glyphs = glyphs | {"Ф": {(x, y) for y, row in enumerate(phi_rows)
                                for x, pixel in enumerate(row) if pixel == "#"}}
    for row_index, row in enumerate(NAME_KEYS):
        for column, char in enumerate(row):
            base = char
            if char in KEYBOARD_ACCENTS:
                # Put the accent in the free tile above the base letter.
                base, accent = KEYBOARD_ACCENTS[char]
                keymap[row_index * 2][column * 2] = first_tile + len(graphics) // 16
                graphics.extend(tiles(accent, 8, 8))
                lowercase_graphics.extend(bytes(16))
            keymap[row_index * 2 + 1][column * 2] = first_tile + len(graphics) // 16
            graphics.extend(tiles({(x + 1, y) for x, y in key_glyphs[base]}, 8, 8))
            lowercase_graphics.extend(tiles({(x + 1, y) for x, y in glyphs[char.lower()]}, 8, 8))
        keycodes.append(bytes(codes[char] for char in row))
    # The case indicator reuses the first three key tiles on both pages.
    keymap[3][-4:-1] = keymap[1][:6:2]
    for row, label in KEYBOARD_LABELS:
        first = first_tile + len(graphics) // 16
        keymap[row][-4:] = bytes(range(first, first + 4))
        points = {(x + 1 + index * 5, y) for index, char in enumerate(label)
                  for x, y in glyphs[char]}
        label_tiles = tiles(points, 32, 8)
        graphics.extend(label_tiles)
        lowercase_graphics.extend(label_tiles)
    (build / "keyboard-ru.bin").write_bytes(graphics)
    (build / "keyboard-ru-lower.bin").write_bytes(lowercase_graphics)

    def db(values):
        return "  db " + ",".join(f"${value:02x}" for value in values)

    start = text.index("org $01dbf3\n") + len("org $01dbf3\n")
    end = text.index("\n\n", start)
    text = text[:start] + "\n".join(db(row) for row in keymap) + text[end:]
    for address, data in default_name_data().items():
        text, count = re.subn(rf"(?m)^org \${address:06x} : db [^\n]+",
                              f"org ${address:06x} : {db(data).strip()}", text)
        if count != 1:
            raise ValueError(f"No default name at ${address:06x}")

    text = replace_once(text, "org $01e141 : jsl load_char", """org $01e141 : jsl load_char
org $01df88 : jsl keyboard_attributes : nop : nop
org $01dfcf : jsl show_keyboard : nop : nop
org $01e060 : jsl keyboard_input
org $01e34a : jsl convert_russian_name
org $01e5e7 : jsl convert_russian_name
org $01fb85 : jsl convert_card_class""")
    text = replace_once(text, """    sec : sbc #$000a : tax
    lda lookup_table,x : and #$00ff : tax
    lda $5f8000,x : and #$00ff ; Length table 0 address""", """    sec : sbc #$00a0 : tax
    lda $5c8000,x : and #$00ff""")
    start = text.index("  lda char_tbl,x\n")
    text = text[:start] + """  lda char_tbl,x
  plx
  cmp #$50 : bcc .done
  pha
  lda $7f681c : and #$40 : beq .capital
  pla
  cmp #$90 : bne .lowercase
  inc : rtl
.lowercase
  clc : adc #$20 : rtl
.capital
  pla
.done
  rtl
char_tbl:
""" + "\n".join(db(row) for row in keycodes) + "\n\n"
    text += f"!keyboard_vram = ${0x6000 + 8 * KEYBOARD_FIRST_TILE:04x}\n"
    text += f"!keyboard_bytes = ${KEYBOARD_TILE_COUNT * 16:04x}\n"
    text += f"!fixed_class_cyrillic = ${FIXED_CLASS_CYRILLIC:02x}\n"
    text += f"!symbol_dialogue_offset = ${NAME_SYMBOL_DIALOGUE - NAME_SYMBOL_SHORT:02x}\n\n"
    text += (ROOT / "tools/name_keyboard.asm").read_text(encoding="ascii")
    text += "\n\nsavepc build/dl.xpc\n"
    source.write_text(text, encoding="ascii")


def default_name_data():
    short = bytes(0x50 + ALPHABET.index(char) for char in DEFAULT_NAME)
    dialogue = bytes(code + 0x50 for code in short)
    slots = bytes(value for code in short for value in (code, 0x20)).ljust(16, b"\x20")
    return {0x00C5E7: dialogue + b"\0", 0x07E352: short + b"\xff",
            0x01DE46: slots + b"\xff"}


def verify_name_keyboard(build, rom):
    for address, expected in default_name_data().items():
        offset = (address >> 16) * 0x8000 + (address & 0x7FFF)
        if rom[offset:offset + len(expected)] != expected:
            raise ValueError(f"The default name is missing at ${address:06x}")
    for filename in ("keyboard-ru.bin", "keyboard-ru-lower.bin"):
        keyboard = (build / filename).read_bytes()
        if len(keyboard) != KEYBOARD_TILE_COUNT * 16 or rom.count(keyboard) != 1:
            raise ValueError(f"The keyboard tiles in {filename} are missing from the ROM")
    if not 0x100 <= KEYBOARD_FIRST_TILE < KEYBOARD_FIRST_TILE + KEYBOARD_TILE_COUNT <= NAME_FIELD_FIRST_TILE:
        raise ValueError("The keyboard overlaps shared BG3 tiles or the name field")
    # Check the assembled 16-bit LDA and store to DMA channel 0's byte count.
    dma_count = b"\xa9" + struct.pack("<H", KEYBOARD_TILE_COUNT * 16) + b"\x8f\x05\x43\x00"
    if dma_count not in rom:
        raise ValueError("The keyboard DMA does not use the atlas byte count")
    keys = {0x100 + tile for tile in rom[0xDBF3:0xDBF3 + 18 * 26] if tile}
    if keys != set(range(KEYBOARD_FIRST_TILE, KEYBOARD_FIRST_TILE + KEYBOARD_TILE_COUNT)):
        raise ValueError("The keyboard tile map disagrees with its graphics")
    for offset in (0xDF88, 0xDFCF, 0xE060, 0xE34A, 0xE5E7):
        if rom[offset] != 0x22 or rom[offset + 3] != 0x40:
            raise ValueError(f"Missing name screen hook at $01{offset:04x}")


def bps_number(number):
    data = bytearray()
    while number >= 128:
        data.append(number & 127)
        number = (number >> 7) - 1
    data.append(number | 128)
    return data


def write_bps(base, target, path):
    patch = bytearray(b"BPS1")
    for number in (len(base), len(target), 0):
        patch.extend(bps_number(number))
    position = 0
    while position < len(target):
        start = position
        same = position < len(base) and base[position] == target[position]
        position += 1
        while position < len(target):
            if (position < len(base) and base[position] == target[position]) != same:
                break
            position += 1
        patch.extend(bps_number(((position - start - 1) << 2) | (0 if same else 1)))
        if not same:
            patch.extend(target[start:position])
    patch.extend(struct.pack("<II", zlib.crc32(base), zlib.crc32(target)))
    patch.extend(struct.pack("<I", zlib.crc32(patch)))
    path.write_bytes(patch)


def verify_bps(base, target, path):
    patch = path.read_bytes()
    trailer = struct.unpack("<III", patch[-12:])
    if patch[:4] != b"BPS1" or trailer != (zlib.crc32(base), zlib.crc32(target), zlib.crc32(patch[:-4])):
        raise ValueError("BPS signature or checksum is invalid")
    payload = iter(patch[4:-12])

    def number():
        value = shift = 0
        for byte in payload:
            value += (byte & 127) << shift
            if byte & 128:
                return value
            shift += 7
            value += 1 << shift
        raise ValueError("Truncated BPS command")

    if (number(), number(), number()) != (len(base), len(target), 0):
        raise ValueError("BPS size fields are invalid")
    result = bytearray()
    while len(result) < len(target):
        command = number()
        length = (command >> 2) + 1
        if command & 3 == 0:
            result.extend(base[len(result):len(result) + length])
        elif command & 3 == 1:
            result.extend(next(payload) for _ in range(length))
        else:
            raise ValueError("Unexpected command in generated BPS")
    if result != target or next(payload, None) is not None:
        raise ValueError("Applying the generated BPS did not reproduce the built ROM")


def prepare_sources(output, stage):
    archive = output / f"upstream-{SOURCE_REVISION}.zip"
    if not archive.is_file():
        print(f"Downloading build sources at {SOURCE_REVISION}", flush=True)
        with tempfile.NamedTemporaryFile(dir=output, delete=False) as pending:
            download = Path(pending.name)
        try:
            with urlopen(SOURCE_URL, timeout=60) as response, download.open("wb") as dest:
                shutil.copyfileobj(response, dest)
            with ZipFile(download) as sources:
                sources.getinfo(f"derlangrisser-{SOURCE_REVISION}/dl.ips")
            download.replace(archive)
        except URLError as error:
            raise SystemExit(f"Cannot download build sources ({error.reason}). "
                             f"Place the ZIP from {SOURCE_URL} at {archive}.") from error
        finally:
            download.unlink(missing_ok=True)

    with ZipFile(archive) as sources:
        sources.extractall(output / "sources")
    source = output / "sources" / f"derlangrisser-{SOURCE_REVISION}"
    for name in ("resources", "toolchain"):
        shutil.copytree(source / name, stage / name, dirs_exist_ok=True)
    # The original text compilers parse CRLF, while GitHub archives can use LF.
    for script in (stage / "resources/scripts").rglob("*.txt"):
        content = script.read_bytes()
        script.write_bytes(content.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    return (source / "dl.ips").read_bytes()


def reference_rom(original, patch):
    if not patch.startswith(b"PATCH"):
        raise ValueError("Invalid reference IPS header")
    result = bytearray(original)
    offset = 5
    while patch[offset:offset + 3] != b"EOF":
        if offset + 5 > len(patch):
            raise ValueError("Truncated reference IPS record")
        address = int.from_bytes(patch[offset:offset + 3], "big")
        size = int.from_bytes(patch[offset + 3:offset + 5], "big")
        offset += 5
        if size:
            data = patch[offset:offset + size]
            offset += size
        else:
            size = int.from_bytes(patch[offset:offset + 2], "big")
            data = patch[offset + 2:offset + 3] * size
            offset += 3
        if len(data) != size:
            raise ValueError("Truncated reference IPS data")
        result.extend(bytes(max(0, address + size - len(result))))
        result[address:address + size] = data
    if hashlib.md5(result).hexdigest() != BASELINE_MD5:
        raise ValueError("The reference IPS did not produce the verified English ROM")
    return result


def build_toolchain(stage, compiler, env):
    # These sources predate UCRT's string helpers and Windows uses 32-bit unsigned long.
    for filename in ("custom/text12i.c", "xkas/libstr.cpp", "xkas/base.h", "xkas/xkas.cpp"):
        source = stage / "toolchain" / filename
        text = source.read_text(encoding="ascii")
        text = re.sub(r"\b(strlwr|strupr)\b", r"xk\1", text)
        if filename == "xkas/base.h":
            text = replace_once(text, "typedef unsigned long  ulong;",
                                "typedef unsigned long long ulong;")
        if filename == "xkas/xkas.cpp":
            text = text.replace('"rb+wb"', '"rb+"')
        source.write_text(text, encoding="ascii")

    binaries = stage / "toolchain/bin"
    binaries.mkdir(exist_ok=True)
    for name in ("makevwf8", "makevwf12", "text8i", "text12i", "bmptoimg",
                 "bdconv", "dcconv", "text12ins"):
        subprocess.run([compiler, "-std=gnu17", "-O2", "-include", "string.h", "-include", "stdlib.h",
                        f"toolchain/custom/{name}.c", "-o", str(binaries / f"{name}.exe")],
                       cwd=stage, env=env, check=True)
    subprocess.run([str(Path(compiler).with_name("g++.exe")), "-std=gnu++17", "-O2", "-Wno-write-strings",
                    "toolchain/xkas/xkas.cpp", "-o", str(binaries / "xkas.exe")],
                   cwd=stage, env=env, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gcc", default="gcc", help="Windows UCRT64 C compiler")
    args = parser.parse_args()
    original = (ROOT / "roms/derlang.sfc").read_bytes()
    if hashlib.md5(original).hexdigest() != REV1_MD5:
        raise ValueError("Expected the clean, headerless Japanese Rev 1 ROM")
    font_address = FONT_ADDRESS
    compiler = shutil.which(args.gcc)
    if not compiler:
        raise ValueError(f"C compiler not found: {args.gcc}")
    if not Path(compiler).with_name("g++.exe").is_file():
        raise ValueError(f"Expected the UCRT64 g++.exe next to {compiler}")
    env = dict(os.environ, PATH=str(Path(compiler).parent) + os.pathsep + os.environ["PATH"])

    output = ROOT / "build"
    stage = output / "work"
    generated = stage / "build"
    generated.mkdir(parents=True, exist_ok=True)
    baseline = reference_rom(original, prepare_sources(output, stage))
    prepare_dialogue(stage)
    build_toolchain(stage, compiler, env)

    def run(name, *arguments):
        subprocess.run([str(stage / "toolchain/bin" / (name + ".exe")), *arguments],
                       cwd=stage, env=env, check=True)

    dst = generated / "dl.sfc"
    dst.write_bytes(original)
    for name in ("makevwf8", "makevwf12", "text8i", "bmptoimg", "bdconv"):
        run(name)
    write_shared_font_labels(stage)
    run("dcconv")
    small_widths = write_fonts(stage)
    inset_prologue(stage)
    prepare_save_windows(stage)
    install_scripts(stage, TRANSLATIONS, (stage / "toolchain/custom/text12i.c").read_text())
    hyphen_code = NAME_SYMBOL_SHORT + NAME_SYMBOLS.index("-")
    encode_labels(stage, TRANSLATIONS, small_widths, hyphen_code)
    run("text12i")
    script_end = 0x220000 + sum((generated / f"sc{i:02}.bin").stat().st_size for i in range(94))
    if script_end > font_address:
        raise ValueError(f"Compiled scripts end at {script_end:#x}, overlapping the dialogue font")
    for name in ("intro", "decomp", "name", "text_a", "text_b", "text_c",
                 "window", "font12", "font8"):
        run("xkas", f"resources/asm/{name}.asm", "build/dl.sfc")
    run("text12ins", "build/dl.sfc")
    patched = bytearray(dst.read_bytes())
    packed_font = (generated / "font-ru.bin").read_bytes()
    if any(baseline[font_address:font_address + len(packed_font)]):
        raise ValueError("The Russian dialogue font would overwrite existing ROM data")
    if patched[font_address:font_address + len(packed_font)] != packed_font:
        raise ValueError("Russian dialogue font was not written to its ROM bank")
    patched[0x7FDC:0x7FE0] = b"\xff\xff\x00\x00"
    checksum = sum(patched) & 0xFFFF
    struct.pack_into("<HH", patched, 0x7FDC, checksum ^ 0xFFFF, checksum)
    verify_name_keyboard(generated, patched)
    verify_labels(stage, patched)
    fixed_classes = (generated / "text8ce-fixed.bin").read_bytes()
    fixed_offset = 0x2E8000
    if (any(baseline[fixed_offset:fixed_offset + len(fixed_classes)])
            or patched[fixed_offset:fixed_offset + len(fixed_classes)] != fixed_classes
            or patched[0xFB68:0xFB6B] != b"\x00\x80\x5d"
            or patched[0xFB70] != 0x5D
            or patched[0xFB85] != 0x22 or patched[0xFB88] != 0x40):
        raise ValueError("The legacy status card class table was not installed safely")
    menu_atlas = (generated / "font16.bin").read_bytes()
    if patched[0x208000:0x208000 + len(menu_atlas)] != menu_atlas:
        raise ValueError("The menu graphics in the ROM differ from the generated atlas")
    print(f"Verified {verify_scripts(stage, patched)} script entries and 94 ROM pointers")
    destination = output / "Der-Langrisser-RU"
    destination.with_suffix(".sfc").write_bytes(patched)
    write_bps(original, patched, destination.with_suffix(".bps"))
    verify_bps(original, patched, destination.with_suffix(".bps"))
    print("BPS reapplies byte for byte to the Japanese Rev 1 ROM")


if __name__ == "__main__":
    main()
