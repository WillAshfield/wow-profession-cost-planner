"""Build a Retail AddOns ZIP. Package only the manifest and its three Lua files."""

import argparse
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

SOURCE = Path(__file__).resolve().parents[1] / "addon" / "CraftLedger"
FILES = ("CraftLedger.toc", "Plan.lua", "Example.lua", "CraftLedger.lua")


def package(destination: Path, example: str | None = None) -> None:
    files = {name: (SOURCE / name).read_bytes() for name in FILES}
    if example is not None:
        # Only ASCII plan codes, with no double quote, backslash or line break.
        # The same Lua validator handles bundled and pasted plans at import.
        if len(example) > 30000 or not re.fullmatch(r"CL1,[A-Za-z0-9%,;:.!~_*'()-]+;END", example):
            raise ValueError("Expected a single CL1 export code.")
        files["Example.lua"] = f'local _, addon = ...\naddon.example = "{example}"\n'.encode()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, "w") as archive:
        for name, data in files.items():
            info = ZipInfo(f"CraftLedger/{name}")
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("dist/CraftLedger.zip"))
    parser.add_argument("--example", type=Path, help="Optional text file with one CL1 export")
    options = parser.parse_args()
    package(
        options.output,
        options.example.read_text(encoding="utf-8").strip() if options.example else None,
    )
    print(options.output)
