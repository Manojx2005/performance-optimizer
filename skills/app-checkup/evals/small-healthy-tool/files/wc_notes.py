"""Count words per note. Usage: python wc_notes.py FOLDER"""
import pathlib
import sys


def count(folder):
    return {p.name: len(p.read_text(encoding="utf-8").split()) for p in sorted(folder.glob("*.md"))}


def main():
    if len(sys.argv) != 2 or not pathlib.Path(sys.argv[1]).is_dir():
        sys.exit(__doc__)
    counts = count(pathlib.Path(sys.argv[1]))
    for name, n in counts.items():
        print(f"{n:6} {name}")
    print(f"{sum(counts.values()):6} total")


if __name__ == "__main__":
    main()
