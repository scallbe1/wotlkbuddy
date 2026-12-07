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
assert(render()=='Priority: 6 - Active quest objective | start ~42 yd')
command('objective 9999999')
assert(render()=='Priority: 6 - Active quest objective | start ~42 yd')
command('delivery unknown')
assert(render()=='Priority: 6 - Quest reward / delivery | distance unknown')
update('turnin', false, true, true)
assert(render()=='Priority: 2 - Resolve active combat / defend')
update('turnin', true, true, false)
assert(render()=='Priority: 1 - Become alive: safely recover corpse')
update('turnin', false, false, true)
assert(render()=='Priority: 4 - Loot verified encounter')
update('turnin', false, false, false)
assert(render()=='Priority: 6 - Quest reward / delivery | distance unknown')
command('resources unknown')
assert(render()=='Priority: 3 - Restore health / mana and buffs')
clear()
update('train', false, false, false)
assert(render()=='Priority: 5 - Due class training')
command('clear unknown')
assert(render()=='')
print('Native activity priority HUD semantics passed')
