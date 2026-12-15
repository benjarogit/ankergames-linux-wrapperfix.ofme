"""Run the Water Tower interaction guard with Lua 5.1 fakes."""
import importlib.util
import pathlib
import subprocess

source = pathlib.Path(__file__).resolve().parents[1] / "scripts/half-life-alyx-novr-subtitles.py"
spec = importlib.util.spec_from_file_location("alyx_helper", source)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)

entry = b'''    Convars:RegisterCommand("useextra", function()
        local player = test_player
        player:Attribute_SetIntValue("used_gravity_gloves", 0)
    end)
'''
patched = helper.fix_water_tower_intro_gate(entry)
assert helper.fix_water_tower_intro_gate(patched) == patched
mock = b'''
local vector = {}
vector.__index = vector
function Vector(x,y,z) return setmetatable({x=x,y=y,z=z},vector) end
vector.__sub=function(a,b) return Vector(a.x-b.x,a.y-b.y,a.z-b.z) end
vector.__add=function(a,b) return Vector(a.x+b.x,a.y+b.y,a.z+b.z) end
vector.__mul=function(a,n) return Vector(a.x*n,a.y*n,a.z*n) end
function vector:Length() return math.sqrt(self.x^2+self.y^2+self.z^2) end
local run, delayed, fired, target, visible, life, mapname, released
local eye=Vector(3135,6048,184)
local model="models/props/chainlink_fence/chainlink_fence_gate_001_64_door.vmdl"
Convars={RegisterCommand=function(_,_,cb) run=cb end}
test_player={
  GetHealth=function()return life end, EyePosition=function()return eye end,
  EyeAngles=function()return {Forward=function()return Vector(-1,0,0) end}end,
  Attribute_SetIntValue=function()released=true end
}
function GetMapName() return mapname end
function IsValidEntity(obj) return obj~=nil end
function TraceLine(trace) trace.hit=visible; trace.enthit=visible and target or nil end
function DoEntFireByInstanceHandle(obj, operation)
  assert(obj==target and operation=="Use"); fired=fired+1
end
local function gate(name,x,yaw,modelname)
  return {
    yaw=yaw, GetClassname=function()return "prop_door_rotating_physics"end,
    GetName=function()return name end, GetModelName=function()return modelname or model end,
    GetOrigin=function()return Vector(x,6082,128)end,
    GetCenter=function()return Vector(x,6048,184)end,
    GetAngles=function(self)return {y=self.yaw}end,
    SetThink=function(_,cb) delayed=cb end
  }
end
local function apply(g, opt)
  opt=opt or {}; target=g; visible=not opt.hidden; mapname=opt.map or "a4_c17_water_tower"
  life=100; fired=0; delayed=nil; released=false
  run()
  if delayed then delayed() end
  return fired
end
'''
cases = b'''
assert(apply(gate("intro_zombie_door",3156,15))==1)
assert(apply(gate("procedural_door_name_0",3020,45))==1)
assert(apply(gate("procedural_door_name_0",3020,-90))==0 and released)
assert(apply(gate("procedural_door_name_0",3023,45))==0)
assert(apply(gate("padlock_door",3020,45))==0)
assert(apply(gate("procedural_door_name_0",3020,45,"phonebooth"))==0)
assert(apply(gate("procedural_door_name_0",3020,45),{hidden=true})==0)
assert(apply(gate("procedural_door_name_0",3020,45),{map="other"})==0)
target=gate("procedural_door_name_0",3020,45); visible=true; mapname="a4_c17_water_tower"; fired=0; delayed=nil
run(); assert(delayed); target.yaw=55; delayed(); assert(fired==0)
print("9 Water Tower interaction checks passed")
'''
subprocess.run(["lua5.1", "-"], input=mock+patched+cases, check=True)
