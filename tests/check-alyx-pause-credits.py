"""Simulate the NoVR pause bindings and the real Vault credits relay."""
import runpy
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
patch = runpy.run_path(str(root / "scripts/half-life-alyx-novr-subtitles.py"))["fix_pause_and_credits"]
fixture = b'''local function bind()
    SendToConsole("bind PAUSE main_menu_exec")
    if ANKER_DISABLED_PAUSE ~= "1" then SendToConsole("bind " .. PAUSE .. " main_menu_exec") end
end
local function use()
        if clearHotelElevatorPicture(player) then return end
        return "normal"
end
'''
tests = b'''
local commands={}
function SendToConsole(cmd) table.insert(commands,cmd) end
PAUSE="P"
DEFAULT_MENU=true
bind()
assert(commands[1]=="bind PAUSE pause" and commands[2]=="bind P pause")
commands={}
DEFAULT_MENU=false
PAUSE="K"
bind()
assert(commands[1]=="bind PAUSE main_menu_exec" and commands[2]=="bind K pause")
commands={}
ANKER_DISABLED_PAUSE="1"
bind()
assert(#commands==1)
local map="a5_vault"
local calls=0
local relay={GetClassname=function() return "logic_relay" end,
 Attribute_GetIntValue=function(self,k,d) return self[k] or d end,
 Attribute_SetIntValue=function(self,k,v) self[k]=v end}
local objs={credits_panel_middle={}, ["@relay_credits_skip"]=relay}
Entities={FindByName=function(_,_,name) return objs[name] end}
function GetMapName() return map end
function clearHotelElevatorPicture() return false end
function IsValidEntity(obj) return obj~=nil end
function DoEntFireByInstanceHandle(obj,cmd)
    assert(obj==relay and cmd=="Trigger")
    calls=calls+1
end
assert(use()=="normal")
map="a5_ending"
objs.credits_panel_middle=nil
assert(use()=="normal")
objs.credits_panel_middle={}
objs["@relay_credits_skip"]=nil
assert(use()=="normal")
objs["@relay_credits_skip"]=relay
assert(calls==0)
use()
use()
assert(calls==1)
objs.credits_panel_middle=nil
assert(use()=="normal")
'''
for nl in (b"\n", b"\r\n"):
    script = patch(fixture.replace(b"\n", nl))
    assert patch(script) == script
    subprocess.run(["lua5.1", "-"], input=script + tests, check=True)
print("Pause and credits checks passed")

# The menu shortcut must be harmless if the binding survives a map transition.
menu = b'''    Convars:RegisterCommand("main_menu_exec", function() end)
local function startup()
            SendToConsole("addon_enable novr")
end
'''
harness = b'''
local trigger, command, map
Convars={RegisterCommand=function(_,name,fn) if name=="ag_quit_from_menu" then trigger=fn end end}
function GetMapName() return map end
function SendToConsole(text) command=text end
'''
check_menu = b'''
DEFAULT_MENU=true
map="startup"
startup()
assert(command=="bind F10 ag_quit_from_menu")
trigger()
assert(command=="quit")
command=nil
map="a5_ending"
trigger()
assert(command==nil)
map="startup"
DEFAULT_MENU=false
startup()
trigger()
assert(command=="addon_enable novr")
'''
assert patch(patch(menu)) == patch(menu)
subprocess.run(["lua5.1", "-"], input=harness+patch(menu)+check_menu, check=True)
print("Native menu exit and gameplay guard passed")
