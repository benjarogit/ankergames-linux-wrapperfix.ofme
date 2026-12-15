"""Check the v19 pocket feedback against a local NoVR vscripts directory."""
import importlib.util
import pathlib
import subprocess
import sys

source = pathlib.Path(__file__).resolve().parents[1] / 'scripts/half-life-alyx-novr-subtitles.py'
spec = importlib.util.spec_from_file_location('alyx_helper', source)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)

live = pathlib.Path(sys.argv[1])
patched = {}
for name, patch in (
    ('novr', helper.fix_battery_pickup),
    ('gravity_gloves', helper.fix_full_battery_pull),
    ('wristpockets', helper.fix_bottle_pocket_hint),
):
    data = patch((live / (name + '.lua')).read_bytes())
    subprocess.run(['luac5.1', '-p', '-'], input=data, check=True)
    assert patch(data) == data, name
    patched[name] = data
n, g, w = (patched[k] for k in ('novr', 'gravity_gloves', 'wristpockets'))
assert g.index(b'AnkerGamesBlockFullBatteryPull(player, thisEntity)') < g.index(b'ApplyAbsVelocityImpulse')
assert w.index(b'AnkerGamesShowBottlePocketHint(playerEnt)') > w.index(b'Storage:SaveString("pocketslots_slot" .. pocketSlotId .. "_objmodel"')
chunk = n[n.index(b'    local function showFullBatteryPocketHint'):n.index(b'    local function collectLooseBattery')]
mock = b'''
local full, mapname, german, hint = true, "a3_distillery", true, nil
DROP_ITEM="j"
INTERACT="e"
GlobalSys = { CommandLineCheck=function() return german end }
local function showNoVRHint(_,msg) hint=msg end
local function GetMapName() return mapname end
local function IsValidEntity(e) return e ~= nil end
local function WristPockets_PlayerHasFreePocketSlot() return not full end
local function make(class,model,parent,locked)
    return {
        GetClassname=function()return class end, GetModelName=function()return model end,
        GetMoveParent=function()return parent end, Attribute_GetIntValue=function()return locked or 0 end
    }
end
'''
cases = b'''
local p = {}
local battery=make("item_hlvr_prop_battery","battery")
assert(AnkerGamesBlockFullBatteryPull(p,battery) and hint:find("[J]",1,true) and hint:find("Taschen voll",1,true))
hint=nil; full=false
assert(not AnkerGamesBlockFullBatteryPull(p,battery) and hint==nil)
full=true
assert(not AnkerGamesBlockFullBatteryPull(p,nil))
assert(not AnkerGamesBlockFullBatteryPull(p,make("prop_physics","unrelated")))
assert(not AnkerGamesBlockFullBatteryPull(p,make("item_hlvr_prop_battery","hologram")))
assert(not AnkerGamesBlockFullBatteryPull(p,make("item_hlvr_prop_battery","battery",{})))
assert(not AnkerGamesBlockFullBatteryPull(p,make("item_hlvr_prop_battery","battery",nil,1)))
assert(hint==nil)
AnkerGamesShowBottlePocketHint(p); assert(hint:find("Flasche eingesteckt",1,true) and hint:find("[J]",1,true))
german=false; AnkerGamesShowBottlePocketHint(p); assert(hint:find("Bottle stored",1,true))
hint=nil; mapname="a4_c17_zoo"; AnkerGamesShowBottlePocketHint(p); assert(hint==nil)
'''
subprocess.run(['lua5.1', '-'], input=mock + chunk + cases, check=True)
print('10 Lua behavior checks; 3 Lua 5.1 syntax/idempotence checks passed')
