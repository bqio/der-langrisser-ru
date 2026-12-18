# Der Langrisser Russian localization

These instructions apply to the entire repository. The target is the Russian
localization of Der Langrisser for Super Famicom, Japanese Rev 1.
Communicate with the user in Russian unless they request another language.
Keep this file in English and player-facing text in Russian.

## Start each session

1. Check `git status --short --branch`. Preserve existing edits, including
   untracked translation files. On this Windows machine, use
   `& 'C:/Program Files/Git/cmd/git.exe'` if the MSYS2 Git on PATH fails.
2. Read the progress and script mapping in `README.md`, then consult
   `GLOSSARY.md` and the actual files in `ru/`. Use the current checkout to
   determine progress. If the user says "next scenario", check both the
   introduction and the dialogue for unfinished work.
3. Read the relevant English entries and nearby Russian scenes before editing.
   Use `ru/sc08.txt` and `ru/sc09.txt` as examples of dialogue and the opening
   entries of `ru/sc03.txt` as examples of narrative layout.

## Translating a scenario

- Find the bank in the README table. Scenario numbers and file numbers differ.
  Some branches share a bank. For example, scenario 3 uses `sc10.txt`.
  Check every affected route before changing shared lines.
- A request to translate a whole scenario includes the introduction in
  `ru/sc03.txt`, the scenario dialogue bank, all alternate branches, battle
  lines, choices, discoveries, hints and outcome messages. Check the title
  and victory/defeat conditions too. Preserve existing translations that fit.
  Review `sc05.txt` only where the separate objective strings are relevant.
- Edit UTF-8 files in `ru/`. Continue an existing file in place. If a bank
  is missing, copy its matching file from `en/` once and translate the copy.
  Never overwrite an existing Russian file with the English original.
  The build discovers translations by filename.
- Treat `en/` as a generated reference and `build/` as disposable output.
  Run the build if the English references are missing. Keep permanent fixes
  in tracked sources. Avoid changing the engine, fonts, graphics or debug
  tools during a text-only task.

## Russian writing and terminology

- Write natural, concise dialogue that sounds right when spoken. Preserve
  meaning, personality, rank, relationships, humor and urgency. Keep ты/вы
  consistent for each pair of speakers. Use ё where appropriate.
- Follow `GLOSSARY.md` for names, titles, factions and places. Check the
  actual interface wording in `sc00.txt`, `sc01.txt`, `sc02.txt`,
  `text8ce.txt` and `text8ne.txt` for commands, spells, items and classes.
  Record new recurring terms in the glossary. Mark uncertain readings with
  † and explain them to the user. Keep editorial notes out of game text.
- Decline fixed names naturally. In dialogue, `{02}` usually inserts the
  player-entered name. Use a construction that accepts the unchanged name,
  such as `{02}, я вверяю тебе жизнь Лианы.` Never hardcode Элвин in its
  place or append a case ending. Check what variables mean in system text.
- Preserve gameplay details precisely, including directions, turn counts,
  targets, rewards, conditions and the meaning of yes/no choices.
- Use punctuation supported by the game font. Follow existing scripts for
  straight quotes, hyphens and three dots. Avoid typographic substitutions.

## Script integrity and layout

- Keep the exact entry count, order, empty slots and final `{end}` in each
  scenario bank. Repeated lines may belong to different events. Never merge
  or deduplicate them. Compact `text8*.txt` tables use one entry per line,
  including blank rows.
- Preserve engine tags and their order within each entry, including `{02}`,
  `{03}`, `{06}{07}` and raw byte escapes. Keep page breaks aligned with
  the meaning of the source. The glossary explains the exception for Latin
  diacritics `{37}`, `{38}` and `{3a}` when replacing entire names.
- Preserve font changes, indentation and positioning. Adjust `{skip N}`
  only for deliberate layout fixes. Keep manual line breaks in introductions,
  objectives and fixed menus. Allow the compiler to wrap ordinary dialogue.
  Aim for at most four lines per dialogue page and allow extra room for
  variable names. Check pixel widths with the project font data when needed.

## Verification and handoff

**Do not run emulator tests. The user personally checks all changes in-game.**
Do not launch Mesen, `Dialogue-Debug.cmd`, Lua playback, automated controller
input or screenshot capture for verification. This includes headless runs.
Use user-provided screenshots and entry numbers to investigate visual issues.

After changing game text, run the standard build from the repository root.

```powershell
& C:/msys64/ucrt64/bin/python.exe tools/build.py
```

If needed, use `python tools/build.py` or add
`--gcc C:/msys64/ucrt64/bin/gcc.exe`. The build requires the user's clean
`roms/derlang.sfc` Rev 1. Check the build output for script validation,
ROM pointers and byte-for-byte BPS verification. Fix errors in the source
without weakening checks. Report any blocked verification accurately.

- Compare edited entries with their English counterparts. Check for missed
  branches, untranslated fragments, broken tags and accidental changes to
  neighboring scenarios. Review the diff, new files and `git diff --check`.
- Update the README progress table when a section is completed. Keep it
  accurate for future sessions. Documentation-only edits need no ROM rebuild.
- Summarize changes and build results in Russian. Give the user the bank and
  one-based entry numbers for any lines that deserve visual review. Count
  empty slots when numbering. Never claim in-game verification.
- Commit or push only when requested. Stage only intended files. Keep ROMs,
  saves, emulator files and generated build artifacts out of Git.
