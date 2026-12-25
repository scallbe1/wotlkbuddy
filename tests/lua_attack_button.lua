-- Attack is recognised on its button and cleared; a managed spell is not (Lua 5.1).
local f=assert(io.open('addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua','r'))
local source=f:read('*a'); f:close()
local code=assert(source:match('\n(local managedMageSpells = {.-)\n%-%- HD clients can expose'))
local slots={[1]=6603,[2]=133}
local cursor
SlashCmdList={}
GetTime=function() return 1 end
GetActionBarPage=function() return 1 end
GetBonusBarOffset=function() return 0 end
GetActionInfo=function(i) if slots[i] then return 'spell',slots[i] end end
HasAction=function(i) return slots[i]~=nil end
IsAttackAction=function(i) return slots[i]==6603 and 1 or nil end
UnitAffectingCombat=function() return nil end
UnitIsDeadOrGhost=function() return nil end
GetCursorInfo=function() return cursor end
PickupAction=function(i) cursor='spell'; slots[i]=nil end
ClearCursor=function() cursor=nil end
for i=1,10 do
    _G['ActionButton'..i]={action=i,IsShown=function() return true end,GetID=function() return i end}
end
local identity=assert(loadstring('local barTooltip\nlocal function slotHasDigitBinding() return true end\n'
    ..code..'\nreturn visibleBarIdentity'))()
local kind,id,name=identity(1)
assert(kind=='spell' and id==6603 and name=='Attack','Attack must be recognised')
local command=SlashCmdList['WOTLKBUDDYBAR']
command('clear 1 6603')
assert(slots[1]==6603,'no edit before the controller asked for the bar')
command('inspect'); command('clear 1 6603')
assert(slots[1]==nil and cursor==nil,'Attack must be gone and the cursor empty')
assert(identity(1)=='empty','the button is free now')
assert(string.find(code,'Counterspell=true',1,true),'Counterspell may be placed')
-- The row about the target's cast
local row=assert(source:match('(    local foeCast.-\n    end)\n'))
local rows={}
local emit=assert(loadstring('return function(appendLine,safe)\n'..row..'\nend'))()
local fixed
UnitCastingInfo=function(unit) assert(unit=='target'); return 'Healing Wave','','','',0,3600,nil,1,fixed end
emit(function(r) table.insert(rows,r) end,function(v) return v end)
fixed=true; emit(function(r) table.insert(rows,r) end,function(v) return v end)
UnitCastingInfo=function() end
emit(function(r) table.insert(rows,r) end,function(v) return v end)
assert(#rows==2 and rows[1]=='TC\tHealing Wave\t2600\t1' and rows[2]=='TC\tHealing Wave\t2600\t0','target cast row')
print('Attack button and target cast passed')
