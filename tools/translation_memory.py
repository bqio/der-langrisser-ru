"""Find reusable dialogue translations from aligned English and Russian banks."""

import argparse
from collections import defaultdict
from pathlib import Path
import re

from full_text import TAG


ROOT = Path(__file__).resolve().parents[1]
ACCENTS = {"{37}", "{38}", "{3a}"}


def entries(path):
    parts = path.read_text(encoding="utf-8-sig").split("{end}")
    if len(parts) < 2 or parts.pop().strip():
        raise ValueError(f"{path}: нет завершающего {{end}}")
    return [part.strip() for part in parts]


def controls(text):
    return [tag for tag in TAG.findall(text) if tag.lower() not in ACCENTS]


def load_banks(root):
    # Exclude fixed menus, title cards, credits and other special layouts.
    banks = {}
    memory = defaultdict(lambda: defaultdict(list))
    for path in sorted((root / "en").glob("sc[0-9][0-9].txt")):
        number = int(path.stem[2:])
        if not (8 <= number <= 82 or 89 <= number <= 93):
            continue
        original = entries(path)
        target = root / "ru" / path.name
        current = entries(target) if target.exists() else original
        if len(original) != len(current):
            raise ValueError(f"{path.name}: число записей не совпадает")
        banks[path.stem] = original, current
        for index, (source, translation) in enumerate(zip(original, current), 1):
            if not re.search("[A-Za-z]", TAG.sub("", source)):
                continue
            text = TAG.sub("", translation)
            if (re.search("[А-Яа-яЁё]", text) and not re.search("[A-Za-z]", text)
                    and controls(source) == controls(translation)):
                memory[source][translation].append(f"{path.stem}:{index}")
    return banks, memory


def suggest(bank, pair, memory, details=False):
    original, current = pair
    draft = current.copy()
    pending = unique = ambiguous = 0
    for index, (source, translation) in enumerate(zip(original, current), 1):
        if source != translation or not re.search("[A-Za-z]", TAG.sub("", source)):
            continue
        pending += 1
        variants = memory.get(source)
        if not variants:
            continue
        if len(variants) == 1:
            draft[index - 1] = next(iter(variants))
            unique += 1
        else:
            ambiguous += 1
        if details:
            print(f"\n{bank}:{index}  {source}")
            for variant, refs in variants.items():
                print(f"  [{', '.join(refs)}] {variant}")
    if pending or details:
        print(f"{bank}  осталось {pending}, один перевод {unique}, "
              f"несколько вариантов {ambiguous}, без совпадений {pending - unique - ambiguous}")
    return draft


def main():
    parser = argparse.ArgumentParser(description="Память переводов диалогов и финальных сцен")
    parser.add_argument("banks", nargs="*", help="Банки для подробного отчёта, например sc44 sc45")
    parser.add_argument("--draft", action="store_true", help="Сохранить черновики в build/memory/")
    args = parser.parse_args()
    if args.draft and not args.banks:
        parser.error("Укажите банки для черновиков")
    try:
        banks, memory = load_banks(ROOT)
        if not banks:
            parser.error("Нет английских банков в en/. Запустите tools/build.py")
        for bank in args.banks:
            if bank not in banks:
                parser.error(f"{bank}: банк диалогов не найден в en/")
        for bank in args.banks or banks:
            draft = suggest(bank, banks[bank], memory, details=bool(args.banks))
            if args.draft:
                path = ROOT / "build" / "memory" / f"{bank}.txt"
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("x", encoding="utf-8", newline="\n") as output:
                    output.writelines(entry + "{end}\n\n" for entry in draft)
                print(path)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
