"""Execute the packaged source in a Lua 5.1 interpreter with synthetic plans."""

from pathlib import Path
from zipfile import ZipFile

import pytest
from lupa.lua51 import LuaRuntime

from tools.package_addon import package

ROUTE = (
    "CL1,eu,2026-03-01T12:30:12.125Z,R,full,301;"
    "M,5,2,2,301,Herb%20%26%20Leaf;S,1,2,100,One;S,2,4,201,Two;END"
)
LIST = "CL1,eu,2026-03-01T12:30:12Z,L,partial,50;M,7,4,2,50,Grass;C,2,1,Tonic;END"


@pytest.fixture
def lua(tmp_path: Path) -> LuaRuntime:
    runtime = LuaRuntime(unpack_returned_tuples=True)
    runtime.execute(Path(__file__).with_name("wow.lua").read_bytes())
    runtime.globals().addon = runtime.table()
    archive = tmp_path / "CraftLedger.zip"
    package(archive, ROUTE)
    with ZipFile(archive) as z:
        for entry in z.read("CraftLedger/CraftLedger.toc").decode().splitlines():
            if entry.endswith(".lua"):
                runtime.execute(
                    z.read("CraftLedger/" + entry), "CraftLedger", runtime.globals().addon
                )
    runtime.execute('event("ADDON_LOADED", "CraftLedger"); SlashCmdList.CRAFTLEDGER()')
    return runtime


def test_example_tracks_bags_and_conditional_steps(lua: LuaRuntime) -> None:
    lua.execute("""
        click("Try example")
        click("Import plan")
        assert(find("0 / 2"))
        count = 4
        event("BAG_UPDATE_DELAYED")
        assert(find("4 / 2"))
        assert(find("Estimated cost    0g 03s 01c"))
        assert(find(1).tip == "Herb & Leaf")
        click(1)
        assert(CraftLedgerDB.items[1])
        click("Route")
        click(2)
        assert(not CraftLedgerDB.crafts[2])
        click(1)
        click(2)
        click(1)
        assert(CraftLedgerDB.crafts[1] and CraftLedgerDB.crafts[2])
        click(2)
        assert(not CraftLedgerDB.crafts[2])
        assert(addon.restore(CraftLedgerDB).route and CraftLedgerDB.crafts[1])
        SlashCmdList.CRAFTLEDGER()
        assert(not CraftLedgerWindow:IsShown())
    """)


def test_import_failure_preserves_progress_and_partial_cost(lua: LuaRuntime) -> None:
    lua.globals().code = LIST
    lua.execute("""
        click("Import")
        find("EditBox"):SetText(code)
        click("Import plan")
        assert(find("Total unknown. Available subtotal    0g 00s 50c    (* partial supply)"))
        click(1)
        click("Import")
        find("EditBox"):SetText("bad")
        click("Import plan")
        assert(find("Cancel"))
        click("Cancel")
        assert(CraftLedgerDB.code == code and CraftLedgerDB.items[1])
        click("Crafts")
        assert(find(1).tip == "Tonic")
    """)


def test_pagination_and_missing_bag_api(lua: LuaRuntime) -> None:
    lua.globals().code = (
        "CL1,eu,2026-03-01T12:30:12Z,L,unavailable,0;"
        + "".join(f"M,{i},1,0,0,Herb{i};" for i in range(1, 10))
        + "C,1,1,Potion;END"
    )
    lua.execute("""
        C_Item = nil
        click("Import")
        find("EditBox"):SetText(code)
        click("Import plan")
        assert(find("? / 1"))
        click(">")
        click(9)
        assert(CraftLedgerDB.items[9])
        click("<")
        assert(find(1).tip == "Herb1\\nAuction supply short by 1")
    """)


@pytest.mark.parametrize(
    "code",
    [
        ROUTE[:-1],
        ROUTE + ";END",
        ROUTE.replace("CL1", "CL2"),
        ROUTE.replace("R,full", "L,full"),
        ROUTE.replace("S,2,4", "S,3,4"),
        ROUTE.replace("301;", "302;"),
        ROUTE.replace("100,One", "99,One"),
        ROUTE.replace("Herb", "%7C"),
        ROUTE.replace("Herb", "%00"),
        ROUTE.replace("Herb", "%GG"),
        ROUTE.replace("Herb", "a" * 30000),
        ROUTE.replace("M,5,2,2", "M,5,2,3"),
        ROUTE.replace("M,5,2,2", "M,5,2,-1"),
        ROUTE.replace("M,5,2,2", "M,5,9007199254740992,2"),
        LIST.replace("partial", "full"),
        LIST.replace("C,2", "C,0"),
        LIST.replace("M,7", "M,7,2,0,0,Other;M,7"),
    ],
)
def test_reject_malformed_import(lua: LuaRuntime, code: str) -> None:
    result, message = lua.globals().addon.parse(code)
    assert result is None
    assert "Invalid" in message
