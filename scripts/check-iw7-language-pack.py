#!/usr/bin/env python3
"""Check the localization file layout used by the AnkerGames IW7 build."""

import argparse
from collections import Counter
from pathlib import Path

IW7_EXTENSIONS = (".ff", ".sabl", ".sabs")


def inspect_directory(directory):
    return Counter(
        entry.suffix.lower()
        for entry in directory.iterdir()
        if entry.is_file() and entry.stat().st_size > 0
    )


def describe(counts):
    return ", ".join(f"{suffix}={count}" for suffix, count in sorted(counts.items())) or "no files"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game_dir", type=Path, help="Directory containing iw7_ship.exe and iw7-mod.exe")
    parser.add_argument("--language", required=True, help="IW7 language directory name, such as german")
    parser.add_argument("--pack-dir", type=Path, help="Check an extracted pack directory outside the game")
    args = parser.parse_args()
    if not args.language.isascii() or not args.language.isidentifier() or args.language != args.language.lower():
        parser.error("--language must be a lowercase IW7 directory name, such as german")
    for executable in ("iw7_ship.exe", "iw7-mod.exe"):
        if not (args.game_dir / executable).is_file():
            parser.error(f"missing {executable} in {args.game_dir}")

    try:
        english = inspect_directory(args.game_dir / "english")
        print(f"Installed English: {describe(english)}")
        candidate = args.pack_dir if args.pack_dir is not None else args.game_dir / args.language
        if not candidate.is_dir():
            print(f"Missing language directory: {candidate}")
            return 1
        files = inspect_directory(candidate)
    except OSError as error:
        parser.error(str(error))

    print(f"Candidate {args.language}: {describe(files)}")
    missing = [extension for extension in IW7_EXTENSIONS if not files[extension]]
    if missing:
        print(f"Missing IW7 file types for full localization: {', '.join(missing)}")
        return 1

    print("IW7 file types present. Verify the build manifest, language selection and in-game content.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
