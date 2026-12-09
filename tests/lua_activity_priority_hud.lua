local file=assert(io.open('addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua','r'))
local src=file:read('*a'); file:close()
local code=assert(src:match('%-%- BEGIN HUD ACTIVITY PRIORITY\n(.-)\n%-%- END HUD ACTIVITY PRIORITY'))
local factory=assert(loadstring([[
return function()
    local value=''
    local workText={}
    local font={SetPoint=function() end,SetWidth=function() end,
        SetJustifyH=function() end,SetText=function(_,s) value=s end}
    local statusFrame={CreateFontString=function() return font end,Show=function() end}
    local SlashCmdList={}
]]..code..[[
    return SlashCmdList['WOTLKBUDDYPRIORITY'],function() return value end,updateActivityPriority,clearActivityPriority
end
]]))
local command,render,update,clear=factory()()
command('objective 42')
assert(render()=='Priority 5 Quest: Work quest objectives | start ~42 yd')
command('objective 9999999')
assert(render()=='Priority 5 Quest: Work quest objectives | start ~42 yd')
command('delivery unknown')
assert(render()=='Priority 5 Quest: Turn in quests | distance unknown')
update('turnin', false, true, true)
assert(render()=='Priority 2 Combat: Defend and win the fight')
update('turnin', false, true, false, true)
assert(render()=='Priority 1 Stay alive: Escape critical danger')
update('turnin', true, true, false)
assert(render()=='Priority 1 Stay alive: Recover corpse safely')
update('turnin', false, false, true)
assert(render()=='Priority 2 Combat: Loot the fight')
update('turnin', false, false, false)
assert(render()=='Priority 5 Quest: Turn in quests | distance unknown')
command('resources unknown')
assert(render()=='Priority 3 Recover: Restore health, mana and buffs')
command('talents unknown')
assert(render()=='Priority 4 Get ready: Spend talent points')
command('flightpath 640')
assert(render()=='Priority 4 Get ready: Learn flight path | start ~640 yd')
command('repair unknown')
assert(render()=='Priority 4 Get ready: Repair equipment')
command('arbitrary 5')
assert(render()=='Priority 4 Get ready: Repair equipment')
clear()
update('train', false, false, false)
assert(render()=='Priority 4 Get ready: Learn class spells')
clear()
update('vendor', false, false, false)
assert(render()=='Priority 4 Get ready: Free bag space')
clear()
update('idle', false, false, false)
assert(render()=='Idle: waiting / refreshing plan')
command('clear unknown')
assert(render()=='')
print('Native activity priority HUD semantics passed')
