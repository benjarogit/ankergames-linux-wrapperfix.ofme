"""Exercise the launcher-managed shortcut HUD with Lua 5.1."""
import importlib.util
import pathlib
import subprocess
import sys

source = pathlib.Path(__file__).resolve().parents[1] / "scripts/half-life-alyx-novr-subtitles.py"
spec = importlib.util.spec_from_file_location("alyx_helper", source)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)

path = pathlib.Path(sys.argv[1])
installed = path.read_bytes()
patch = helper.fix_desktop_weapon_hud(installed)
assert patch != installed or b"AnkerGames configurable cheat shortcuts" in installed
assert helper.fix_desktop_weapon_hud(patch) == patch
patch = helper.fix_managed_control_transfers(patch)
assert helper.fix_managed_control_transfers(patch) == patch
assert patch.count(b'if ANKER_DISABLED_CONSOLE ~= "1" then') == 2
assert b"AnkerGames managed key transfers v4" in patch
subprocess.run(["luac5.1", "-p", "-"], input=patch, check=True)
mock = b'''
local bound, text, tick
function GetMapName() return "a5_ending" end
INTERACT="E"; RELOAD="R"; FLASHLIGHT="F"; USE_HEALTHPEN="B"
QUICK_SAVE="F5"; QUICK_LOAD="F9"; CONSOLE="U"; NOCLIP="J"
GlobalSys={CommandLineCheck=function(_,key) return key=="-ankergames-german" end}
Convars={RegisterCommand=function()end,GetInt=function()return 0 end,GetBool=function()return false end}
Entities={FindByName=function()end,FindByClassname=function()end}
local actor={GetHealth=function()return 10 end,IsNoclipping=function()return false end,SetThink=function(_,cb)tick=cb end}
function IsValidEntity(obj) return obj~=nil end
function SendToConsole(cmd) local k=cmd:match("^bind ([^ ]+)"); if k then bound[k]=cmd end end
function Time()return 10 end
function SpawnEntityFromTableSynchronous(_,spec)text=spec.message; return {} end
function DoEntFireByInstanceHandle()end
'''
cases = b'''
local function reset() bound={}; text=nil; watchDesktopWeapon(actor); tick() end
ANKER_IMPULSE_101="V"; ANKER_GOD_MODE="N"
reset()
assert(bound.V:find("impulse 101",1,true) and bound.N:find("ankergames_toggle_god",1,true))
assert(bound.F8 and bound.F7 and not bound.I and not bound.O)
assert(text:find("[V] Impulse 101",1,true) and text:find("[N] Gottmodus",1,true))
assert(text:find("[U] Konsole",1,true) and text:find("[J] Noclip: Aus",1,true))
RELOAD="V"; ANKER_GOD_MODE="J"
reset()
assert(not bound.V and not bound.J and text:find("[F8] Impulse 101",1,true) and text:find("[F7] Gottmodus",1,true))
RELOAD="R"; ANKER_IMPULSE_101=nil; ANKER_GOD_MODE='invalid;command'
reset()
assert(bound.I and bound.O and text:find("[O] Gottmodus",1,true))
ANKER_IMPULSE_101="Y"; ANKER_GOD_MODE="Y"
reset()
assert(bound.Y:find("impulse 101",1,true) and text:find("[F7] Gottmodus",1,true))
ANKER_DISABLED_ANKER_IMPULSE_101="1"; ANKER_DISABLED_ANKER_GOD_MODE="1"; ANKER_DISABLED_CONSOLE="1"
reset()
assert(not bound.Y and not bound.F7 and not bound.F8 and not text:find("Impulse 101",1,true)
    and not text:find("Gottmodus",1,true) and not text:find("Konsole",1,true))
ANKER_DISABLED_ANKER_IMPULSE_101="0"; ANKER_DISABLED_ANKER_GOD_MODE="0"; ANKER_DISABLED_CONSOLE="0"
reset()
assert(bound.Y and text:find("Impulse 101",1,true) and text:find("Konsole",1,true))
print("9 managed shortcut/HUD behavior checks passed")
'''
subprocess.run(["lua5.1", "-"], input=mock+helper.ACTIVE_WEAPON_HUD_SCRIPT+cases, check=True)
