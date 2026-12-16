"""Install and check the Russian interface text in the build stage."""

import re
import struct


LOCALIZED_SCRIPTS = (0, 1, 2, 83, 84, 86, 87, 88)
SAVE_CAPTIONS = {1, 88}

# Coordinates in the English build's menu atlas. Each slot is eight pixels wide.
MENU_LABELS = (
    (0x5D, 4, "Бой"), (0x61, 5, "Натиск"), (0x66, 5, "Защита"), (0x6B, 5, "Вручную"),
    (0x70, 8, "Командир"), (0x78, 4, "В бой"), (0x7C, 8, "Нанять"),
    (0x84, 7, "Оснастить"), (0x8B, 7, "Выставить"), (0x92, 5, "Готово"),
    (0x97, 3, "Куп."), (0x9A, 3, "Прод."), (0x9D, 4, "Экип."),
    (0xA1, 7, "Сохранить"), (0xA8, 7, "Загрузить"), (0xAF, 7, "Цели"),
    (0xB6, 5, "Опции"), (0xBB, 7, "Конец хода"), (0xC2, 6, "Пусто"),
    (0xC8, 6, "Сценарий"), (0xCE, 5, "Дальше"),
    (0xD3, 8, "Скорость"), (0xDB, 7, "Оформление"),
    (0xE2, 8, "Режим звука"), (0xEA, 5, "Бои"), (0xEF, 3, "Быст."),
    (0xF2, 5, "Обычно"), (0xF7, 5, "Стерео"), (0x100, 6, "Моно"),
    (0x106, 5, "Показ"), (0x10B, 3, "Проп."),
    (0x10E, 3, "Ход"), (0x111, 9, "Ход врага"),
    (0x11A, 9, "Итоги боя"), (0x123, 4, "Деньги"),
    (0x127, 16, "Введите ваше имя"), (0x137, 4, "Магия"),
    (0x13B, 4, "Ремикс"), (0x13F, 5, "Классич."),
)
TAG = re.compile(r"\{[^}]+\}")
TOKEN = re.compile(r"\{[^}]+\}|[^\s{}]+| +")
ENGINE_TAG = re.compile(r"\{(?:02|03|06|07|end|\\x[0-9a-f]{2})\}", re.I)
ALPHABET = "".join(map(chr, range(0x410, 0x450))) + "Ёё"
SHORT_LABELS = {
    "Мастер меча": "Мастер меча", "Магистр рыцарей": "Рыцарь-магистр",
    "Королевская стража": "Корол. стража", "Верховный жрец": "Верх. жрец",
    "Повелитель драконов": "Владыка др.", "Повелитель змеев": "Владыка зм.",
    "Серебряный рыцарь": "Серебр. рыцарь", "Рыцарь единорога": "Рыц. единорога",
    "Адская гончая": "Адск. гончая", "Летающий отряд": "Лётный отряд",
    "Таинственный рыцарь": "Таинств. рыц.",
}
TRANSLITERATION = str.maketrans(
    "abcdefghijklmnopqrstuvwxyz", "абкдефгхийклмнопкрстуввхыз")


def russian_label(text):
    if re.search(r"[А-Яа-яЁё]", text):
        return text
    text = text.lower()
    for source, target in (("shch", "щ"), ("ch", "ч"), ("sh", "ш"), ("zh", "ж"),
                           ("kh", "х"), ("yu", "ю"), ("ya", "я"), ("ts", "ц")):
        text = text.replace(source, target)
    return text.translate(TRANSLITERATION).capitalize()


def font_widths(build, c_source):
    table = c_source.split("byte lookup_table[] = {")[1].split("};")[0]
    lookup = [int(value, 16) for value in re.findall(r"0x[0-9a-f]+", table)]
    latin = {char: base + index for chars, base in (
        ("ABCDEFGHIJKLMNOPQRSTUVWXYZ", 0x0A), ("abcdefghijklmnopqrs", 0x24),
        ("tuvwxyz", 0x55), ("0123456789", 0x61), (".,!?'", 0x50),
        ("+:*/", 0x71),
    ) for index, char in enumerate(chars)}
    latin.update({" ": 0x5C, "-": 0x72, ":": 0x73, "*": 0x74, "/": 0x75, '"': 0x6B})
    russian = dict(zip(ALPHABET, (build / "font-ru.bin").read_bytes()[:66], strict=True))
    return [russian | {
        char: widths[lookup[code - 10]] for char, code in latin.items()
    } for widths in [(build / f"fontv{bank}.bin").read_bytes()[:128] for bank in range(6)]]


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


def window_rows(script, entry):
    if script == 86 and 6 <= entry < 86 and (entry - 6) % 4 != 0:
        return 1
    if script == 0 and entry in SAVE_CAPTIONS:
        return 1
    if script in {86, 87}:
        return 3
    return None


def install_scripts(stage, translations, c_source):
    files = stage / "resources/scripts/en"
    fonts = font_widths(stage / "build", c_source)
    raw_widths = c_source.split("byte line_width[] = {")[1].split("};")[0]
    widths = [int(s) for s in re.findall(r"\d+", re.sub(r"//[^\n]*", "", raw_widths))]
    for n in LOCALIZED_SCRIPTS:
        source = files / f"sc{n:02}.txt"
        localized = (translations / source.name).read_text(encoding="utf-8-sig")
        reference = source.read_text(encoding="cp1251")
        goal = 176 if n in {86, 87} else 166 if n == 0 else widths[n] or 192
        original = reference.split("{end}")
        translated = localized.split("{end}")
        if len(original) != len(translated) or translated[-1].strip():
            raise ValueError(f"{source.name}: the translation has the wrong number of entries")
        shaped = []
        for index, (english, russian) in enumerate(zip(original[:-1], translated[:-1], strict=True)):
            if ENGINE_TAG.findall(english) != ENGINE_TAG.findall(russian):
                raise ValueError(f"{source.name}:{index}: game control tags changed")
            if bool(TAG.sub("", english).strip()) != bool(TAG.sub("", russian).strip()):
                raise ValueError(f"{source.name}:{index}: missing or unexpected text")
            if len(russian) > 6500:
                raise ValueError(f"{source.name}:{index}: longer than the assembler text buffer")
            # Each quiz question is followed by three separate cursor rows.
            quiz_answer = n == 86 and 6 <= index < 86 and (index - 6) % 4 != 0
            limit = 152 if quiz_answer else 80 if n == 0 and index in SAVE_CAPTIONS else goal
            if n in {86, 87} and not quiz_answer:
                russian = "{06}{07}\n".join(" ".join(page.split())
                                             for page in russian.split("{06}{07}"))
            try:
                fitted = fit_script(russian.strip() + "{end}", fonts, limit,
                                    keep_rows=quiz_answer or n in {0, 1, 2, 83}).strip()
            except ValueError as error:
                raise ValueError(f"{source.name}:{index}: {error}") from error
            max_rows = window_rows(n, index)
            if max_rows is not None:
                for page in fitted.split("{06}{07}"):
                    if len(page.strip().splitlines()) > max_rows:
                        raise ValueError(f"{source.name}:{index}: more than {max_rows} rows: {page!r}")
            shaped.append(fitted)
        source.write_bytes(("\r\n\r\n".join(s.replace("\n", "\r\n") for s in shaped)
                            + "\r\n\r\n").encode("cp1251"))


def encode_labels(stage, translations, glyph_widths, hyphen_code):
    build = stage / "build"
    scripts = stage / "resources/scripts"
    widths = glyph_widths | {" ": 4}
    codes = {char: 0x50 + index for index, char in enumerate(ALPHABET)}
    codes.update({" ": 0xAF, "-": hyphen_code})
    for filename, base, count in (("text8ce", 0x8200, 255), ("text8ne", 0xC200, 167)):
        source = (scripts / (filename + ".txt")).read_text().splitlines()
        localized = (translations / (filename + ".txt")).read_text(encoding="utf-8").splitlines()
        if len(source) != len(localized):
            raise ValueError(f"{filename}: different number of translated entries")
        pointers = bytearray()
        content = bytearray()
        for raw in localized + [""] * (count - len(localized)):
            label = russian_label(SHORT_LABELS.get(raw, raw))
            label = re.sub(r"[^А-Яа-яЁё -]", "", label)
            label = label.strip()
            # The battle menu copies at most 15 characters followed by the terminator.
            while sum(widths[char] for char in label) > 80 or len(label) > 15:
                words = label.split()
                if len(words) > 1 and len(words[0]) > 4:
                    label = words[0][:3] + " " + " ".join(words[1:])
                else:
                    label = label[:-1].rstrip()
            if raw.strip() and not label:
                raise ValueError(f"{filename}: unsupported label {raw!r}")
            pointers.extend(struct.pack("<H", base + len(content)))
            content.extend(codes[char] for char in label)
            content.append(0xFF)
        if len(pointers) != count * 2 or len(content) > 0x3E00:
            raise ValueError(f"{filename}: the label table does not fit in its ROM bank")
        (build / (filename + ".ptr")).write_bytes(pointers)
        (build / (filename + ".bin")).write_bytes(content)


def verify_scripts(stage, rom):
    build = stage / "build"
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
