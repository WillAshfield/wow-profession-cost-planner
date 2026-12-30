"""Check the installation layout without requiring a WoW client."""

from pathlib import Path
from zipfile import ZipFile

import pytest

from tools.package_addon import package


def test_addon_zip_matches_toc(tmp_path: Path) -> None:
    target = tmp_path / "CraftLedger.zip"
    package(target)
    with ZipFile(target) as archive:
        assert archive.testzip() is None
        toc = archive.read("CraftLedger/CraftLedger.toc").decode()
        assert "## Interface: 120107" in toc
        assert "## SavedVariablesPerCharacter: CraftLedgerDB" in toc
        lua = [line for line in toc.splitlines() if line.endswith(".lua")]
        assert lua == ["Plan.lua", "Example.lua", "CraftLedger.lua"]
        assert archive.namelist() == [
            "CraftLedger/CraftLedger.toc",
            *(f"CraftLedger/{n}" for n in lua),
        ]


@pytest.mark.parametrize("invalid", ['CL1,";print(1);END', "CL1,\\;END", "CL1,\n;END", "bad"])
def test_package_rejects_unsafe_examples(tmp_path: Path, invalid: str) -> None:
    with pytest.raises(ValueError):
        package(tmp_path / "test.zip", invalid)
