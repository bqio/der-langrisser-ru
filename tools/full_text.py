"""Install and check the Russian interface text in the build stage."""

import re
import struct


UI_BANKS = {0, 1, 2, 3, 5, 83, 84, 85, 86, 87, 88}
# One-based sc00 entry numbers, usable pixels after borders and cursor.
UNIT_TYPES = range(104, 122)
MENU_WIDTHS = {
    1: 120, 2: 80, 3: 24, 4: 24, 5: 192, 6: 144, 7: 144, 8: 168,
    9: 192, 10: 176, 14: 152, 49: 80, 62: 88, 63: 88, 64: 144,
    67: 128, 74: 104, 76: 80, 77: 176, 78: 192, 80: 192, 81: 192,
    82: 128, 83: 144, 84: 192, 85: 192, 86: 192, 87: 192, 88: 192,
    89: 80, 90: 104, 101: 80, 102: 192, 103: 112,
    **dict.fromkeys(UNIT_TYPES, 56),
}
ITEM_LABEL_WIDTH = 12 * 8
HIRE_LABEL_WIDTH = 10 * 8
# Both lists reserve one tile per border, 10px for the cursor and 2px of padding.
MAGIC_WINDOW_TILES = 18
MAGIC_LABEL_WIDTH = (MAGIC_WINDOW_TILES - 2) * 8 - 12
MAGIC_LABELS = set(range(16, 48)) | set(range(90, 100))

TAG = re.compile(r"\{[^}]+\}")
TOKEN = re.compile(r"\{[^}]+\}|[^\s{}]+| +")
ENGINE_TAG = re.compile(r"\{(?:02|03|06|07|end|\\x[0-9a-f]{2})\}", re.I)
ALPHABET = "".join(map(chr, range(0x410, 0x450))) + "Ёё"
SHORT_LABELS = {
    "Королевская стража": "Корол. стража", "Королевский улан": "Корол. улан",
    "Повелитель драконов": "Повел. драконов", "Повелитель змеев": "Владыка змеев",
    "Серебряный рыцарь": "Серебр. рыцарь", "Рыцарь единорога": "Рыц. единорога",
    "Таинственный рыцарь": "Таинств. рыцарь", "Тёмная принцесса": "Тёмн. принцесса",
    "Владыка вампиров": "Лорд вампиров", "Вожак динозавров": "Вожак диноз.",
    "Костяной динозавр": "Костяной диноз.",
}


def encoded_widths(build, c_source):
    table = c_source.split("byte lookup_table[] = {")[1].split("};")[0]
    lookup = [int(value, 16) for value in re.findall(r"0x[0-9a-f]+", table)]
    russian = (build / "font-ru.bin").read_bytes()[:len(ALPHABET)]
    result = []
    for bank in range(6):
        widths = (build / f"fontv{bank}.bin").read_bytes()[:128]
        result.append({i: widths[glyph] for i, glyph in enumerate(lookup, 10)}
                      | dict(enumerate(russian, 0xA0)))
    return result


def font_widths(build, c_source):
    latin = {char: base + index for chars, base in (
        ("ABCDEFGHIJKLMNOPQRSTUVWXYZ", 0x0A), ("abcdefghijklmnopqrs", 0x24),
        ("tuvwxyz", 0x55), ("0123456789", 0x61), (".,!?'", 0x50),
        ("+:*/", 0x71),
    ) for index, char in enumerate(chars)}
    latin.update({" ": 0x5C, "-": 0x72, ":": 0x73, "*": 0x74, "/": 0x75, '"': 0x6B})
    latin.update({char: code for code, char in enumerate(ALPHABET, 0xA0)})
    return [{char: widths[code] for char, code in latin.items()}
            for widths in encoded_widths(build, c_source)]


def fit_script(text, fonts, limit, keep_rows):
    """Wrap translated text and clamp left insets that exceeded their original slots."""
    rows = []
    font = 0
    for line in text.splitlines():
        pending = ""
        used = 0
        space = False
        out = []
        for word in TOKEN.findall(line):
            if word.isspace():
                space = True
                continue
            if word.startswith("{font"):
                font = int(word[5])
            if word in {"{end}", "{07}", "{06}"}:
                pending += word
                if word != "{06}":
                    font = 0
                space = False
                continue
            if word.startswith("{skip "):
                length = int(word[6:-1])
                if not used and length > 10:
                    # Long leading skips were computed from the old English caption.
                    following = line.split(word, 1)[1]
                    caption = TAG.sub("", following)
                    caption_width = sum(fonts[font].get(char, 7) for char in caption)
                    length = min(length, max(1, (limit - caption_width) // 2))
                    word = "{skip " + str(length) + "}"
            elif word in {"{02}", "{03}"}:
                length = {"{02}": 64, "{03}": 35}[word]
            elif TAG.fullmatch(word):
                length = 0
            else:
                length = sum(fonts[font].get(char, 7) for char in word)
            gap = fonts[font][" "] if space and used else 0
            if used and used + gap + length > limit and not keep_rows:
                out.append(pending.rstrip())
                pending = ""
                used = gap = 0
            if length > limit:
                raise ValueError(f"Single token wider than its window: {word}")
            if keep_rows and used + gap + length > limit:
                raise ValueError(f"Fixed-width menu label exceeds {limit}px: {line}")
            pending += (" " if gap else "") + word
            used += gap + length
            space = False
        out.append(pending.rstrip())
        rows.extend(out)
    return "\n".join(rows).strip() + "\n\n"


def window_width(script, entry):
    if script == 0:
        if entry in MAGIC_LABELS:
            return MAGIC_LABEL_WIDTH
        return MENU_WIDTHS.get(entry + 1, 166)
    if script == 2 and entry < 37:
        return ITEM_LABEL_WIDTH
    if script == 83 and entry < 4:
        return 80 if entry == 0 else 72
    if script == 88 or (script == 84 and entry in (7, 8)):
        return 160
    if script == 86 and 6 <= entry < 86 and (entry - 6) % 4:
        return 152
    return 176 if script in {85, 86, 87} else 192


def window_rows(script, entry):
    if script == 84:
        # Demo dialogue and starfield pages, then one line per scroll entry.
        return 4 if entry < 14 else 1
    if script == 86 and 6 <= entry < 86 and (entry - 6) % 4 != 0:
        return 1
    if script == 0 and (entry + 1 in MENU_WIDTHS or entry in MAGIC_LABELS):
        return 1
    if script in {1, 2, 83}:
        return 1
    if script in {86, 87, 88}:
        return 3
    return None


def install_scripts(stage, translations, c_source):
    files = stage / "resources/scripts/en"
    fonts = font_widths(stage / "build", c_source)
    for path in sorted(translations.glob("sc[0-9][0-9].txt")):
        n = int(path.stem[2:])
        source = files / path.name
        localized = path.read_text(encoding="utf-8-sig")
        reference = source.read_text(encoding="cp1251")
        if localized == reference:
            continue
        original = reference.split("{end}")
        translated = localized.split("{end}")
        if len(original) != len(translated) or translated[-1].strip():
            raise ValueError(f"{source.name}: the translation has the wrong number of entries")
        shaped = []
        for index, (english, russian) in enumerate(zip(original[:-1], translated[:-1], strict=True)):
            magic_label = n == 0 and index in MAGIC_LABELS
            if n not in {0, 1, 2, 83} and english.strip() == russian.strip():
                shaped.append(english.lstrip("\n") + "{end}")
                continue
            if n == 3 and index == 0 and "{03}" not in russian:
                # The map already displays the number above the prologue.
                english = english.replace("Scenario {03}", "", 1)
            if ENGINE_TAG.findall(english) != ENGINE_TAG.findall(russian):
                raise ValueError(f"{source.name}:{index}: game control tags changed")
            if bool(TAG.sub("", english).strip()) != bool(TAG.sub("", russian).strip()):
                raise ValueError(f"{source.name}:{index}: missing or unexpected text")
            if len(russian) > 6500:
                raise ValueError(f"{source.name}:{index}: longer than the assembler text buffer")
            # Preserve manual page layout in story text, including untranslated pages.
            if 3 <= n <= 82 or n == 85 or n >= 89:
                if n == 3 and index == 0:
                    fit_script(russian.strip(), fonts, 184, keep_rows=True)
                shaped.append(russian.lstrip("\n") + "{end}")
                continue
            # Each quiz question is followed by three separate cursor rows.
            quiz_answer = n == 86 and 6 <= index < 86 and (index - 6) % 4 != 0
            limit = window_width(n, index)
            if magic_label:
                if len(russian.strip().splitlines()) != 1 or "{07}" in russian:
                    raise ValueError(f"{source.name}:{index}: magic list requires a single line")
            if n in {86, 87} and not quiz_answer:
                russian = "{06}{07}\n".join(" ".join(page.split())
                                             for page in russian.split("{06}{07}"))
            try:
                fitted = fit_script(russian.strip() + "{end}", fonts, limit,
                                    keep_rows=quiz_answer or n in {0, 1, 2, 83, 84, 88}).strip()
            except ValueError as error:
                raise ValueError(f"{source.name}:{index + 1}: {error}") from error
            max_rows = window_rows(n, index)
            if max_rows is not None:
                for page in fitted.split("{06}{07}"):
                    if len(page.strip().splitlines()) > max_rows:
                        raise ValueError(f"{source.name}:{index}: more than {max_rows} rows: {page!r}")
            shaped.append(fitted)
        # text12i consumes one newline after each page break, even before {end}.
        output = re.sub(r"\{07\}(?!\n)", "{07}\n", "\n\n".join(shaped))
        source.write_bytes((output + "\n\n").replace("\n", "\r\n").encode("cp1251"))


def encode_labels(stage, translations, glyph_widths, symbols):
    build = stage / "build"
    scripts = stage / "resources/scripts"
    widths = glyph_widths | {" ": 4}
    codes = {char: 0x50 + index for index, char in enumerate(ALPHABET)}
    codes.update({" ": 0xAF, **symbols})
    for filename, base, count in (("text8ce", 0x8200, 255), ("text8ne", 0xC200, 167)):
        source = (scripts / (filename + ".txt")).read_text().splitlines()
        path = translations / (filename + ".txt")
        if not path.exists():
            continue
        localized = path.read_text(encoding="utf-8-sig").splitlines()
        english = (build / (filename + ".bin")).read_bytes().split(b"\xff")[:-1]
        if len(source) != len(localized):
            raise ValueError(f"{filename}: different number of translated entries")
        pointers = bytearray()
        content = bytearray()
        for original, raw, legacy in zip(source, localized, english, strict=True):
            pointers.extend(struct.pack("<H", base + len(content)))
            if raw == original:
                content.extend(legacy + b"\xff")
                continue
            label = SHORT_LABELS.get(raw, raw).strip()
            if not label or any(c not in codes for c in label):
                raise ValueError(f"{filename}: unsupported label {raw!r}")
            if len(label) > 15 or sum(widths[c] for c in label) > HIRE_LABEL_WIDTH:
                raise ValueError(f"{filename}: add a shorter label for {raw!r} in SHORT_LABELS")
            content.extend(codes[char] for char in label)
            content.append(0xFF)
        if len(pointers) != count * 2 or len(content) > 0x3E00:
            raise ValueError(f"{filename}: the label table does not fit in its ROM bank")
        (build / (filename + ".ptr")).write_bytes(pointers)
        (build / (filename + ".bin")).write_bytes(content)


def verify_window_widths(bank, script, fonts):
    """Measure final rows, including compiler-generated spacing and runtime inserts."""
    data = iter(script)
    entry = font = pixels = inserts = 0
    first_line = True
    for code in data:
        if code in (0, 7, 8):
            # The game appends sc00 #60 directly to the spell name.
            if bank == 0 and entry == 59 and first_line and (code != 8 or pixels > 1):
                raise ValueError("sc00:60: expected a leading line break after the spell")
            first_line = code == 0
            limit = window_width(bank, entry)
            if pixels > limit:
                raise ValueError(f"sc{bank:02}:{entry + 1}: compiled row {pixels}px exceeds {limit}px")
            pixels = 0
            if code != 8:
                font = 0
            if code == 0:
                entry += 1
                inserts = 0
        elif code == 6:
            continue
        elif code == 0x9F:
            pixels += next(data)
        elif 0x90 <= code <= 0x95:
            font = code - 0x90
        elif code == 0x82:
            pixels += 35  # Up to five digits.
        elif code == 2:
            number = entry + 1
            if bank == 0 and number in {9, 10, 50, 51, 85, 86}:
                pixels += ITEM_LABEL_WIDTH
            elif bank == 0 and number == 61:
                pixels += 100  # Class name.
            elif bank == 0 and number == 64:
                pixels += 67 if inserts == 0 else 56  # Affiliation and unit type.
            else:
                pixels += 64
            inserts += 1
        else:
            pixels += fonts[font][code]


def verify_scripts(stage, rom):
    build = stage / "build"
    fonts = encoded_widths(build, (stage / "toolchain/custom/text12i.c").read_text())
    source = stage / "resources/scripts/en"
    pointers = (build / "sc.bin").read_bytes()
    if len(pointers) != 94 * 3:
        raise ValueError("Wrong number of scenario pointers")
    offset = 0x220000
    entries = 0
    for index in range(94):
        script = (build / f"sc{index:02}.bin").read_bytes()
        pointer = int.from_bytes(pointers[3 * index:3 * index + 3], "little")
        if 0x120000 + pointer != offset or rom[offset:offset + len(script)] != script:
            raise ValueError(f"sc{index:02}: inconsistent ROM pointer or data")
        if index in UI_BANKS:
            verify_window_widths(index, script, fonts)
        file = source / f"sc{index:02}.txt"
        if file.exists():
            text = file.read_text(encoding="cp1251")
            bytes_iter = iter(script)
            records = 0
            rows = 1
            counts = {0x02: 0, 0x82: 0}
            for byte in bytes_iter:
                if byte == 0x9f:
                    if next(bytes_iter, None) is None:
                        raise ValueError(f"sc{index:02}: unterminated positioning code")
                elif byte == 0:
                    records += 1
                    rows = 1
                elif byte == 0x07:
                    rows = 1
                elif byte == 0x08:
                    rows += 1
                    maximum = window_rows(index, records)
                    if maximum is not None and rows > maximum:
                        raise ValueError(f"sc{index:02}:{records}: excess compiled line breaks")
                elif byte in counts:
                    counts[byte] += 1
            if (records, counts[0x02], counts[0x82]) != (
                text.count("{end}"), text.count("{02}"), text.count("{03}")
            ):
                raise ValueError(f"sc{index:02}: compiled entry or variable count differs")
            entries += records
        offset += len(script)
    return entries


def verify_labels(stage, rom):
    build = stage / "build"
    for name, offset, base, count in (
        ("text8ce", 0x2F0000, 0x8200, 255),
        ("text8ne", 0x2F4000, 0xC200, 167),
    ):
        pointers = (build / (name + ".ptr")).read_bytes()
        labels = (build / (name + ".bin")).read_bytes()
        if rom[offset:offset + count * 2] != pointers:
            raise ValueError(f"{name}: the ROM pointer table differs")
        if rom[offset + 0x200:offset + 0x200 + len(labels)] != labels:
            raise ValueError(f"{name}: the ROM labels differ")
        entries = labels.split(b"\xff")
        if len(entries) != count + 1 or entries[-1]:
            raise ValueError(f"{name}: invalid label terminators")
        pointer = base
        for (stored,), label in zip(struct.iter_unpack("<H", pointers), entries[:-1], strict=True):
            if stored != pointer:
                raise ValueError(f"{name}: pointer does not land at a label")
            pointer += len(label) + 1
