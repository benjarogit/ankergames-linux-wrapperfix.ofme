"""Check the door target in the generated Lua without a game install."""
from pathlib import Path
import runpy
import subprocess

root = Path(__file__).resolve().parents[1]
patch = runpy.run_path(str(root / "scripts/half-life-alyx-novr-subtitles.py"))["fix_door_handle_target"]
lookup = b'    local door = Entities:FindByClassnameNearest("prop_door_rotating_physics", thisEntity:GetOrigin(), 60)'
fixture = b"""local function target(parent, nearest)
    local thisEntity = { GetMoveParent=function() return parent end, GetOrigin=function() return 1 end }
    local Entities = { FindByClassnameNearest=function(_, class, pos, radius)
        assert(class=="prop_door_rotating_physics" and pos==1 and radius==60)
        return nearest
    end }
    local function IsValidEntity(e) return e and not e.deleted end
""" + lookup + b"""
    return door
end
local function physics() return "prop_door_rotating_physics" end
local bedroom, bathroom = {GetClassname=physics}, {GetClassname=physics}
assert(target(bedroom, bathroom)==bedroom)
assert(target(bathroom, bedroom)==bathroom)
assert(target(nil, bathroom)==bathroom)
assert(target({deleted=true}, bedroom)==bedroom)
assert(target({GetClassname=function() return "prop_dynamic" end}, bedroom)==bedroom)
assert(target(nil, nil)==nil)
"""
for newline in (b"\n", b"\r\n"):
    result = patch(fixture.replace(b"\n", newline))
    assert patch(result) == result
    assert b"\n" not in result.replace(newline, b"")
    subprocess.run(["lua5.1", "-"], input=result, check=True)
print("Vault door routing passed for LF and CRLF")
