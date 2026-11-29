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
    return SlashCmdList['WOTLKBUDDYPRIORITY'],function() return value end
end
]]))
local command,render=factory()()
command('objective 42')
assert(render()=='Priority: Active quest objective | start ~42 yd')
command('objective 9999999')
assert(render()=='Priority: Active quest objective | start ~42 yd')
command('delivery unknown')
assert(render()=='Priority: Quest reward / delivery | distance unknown')
command('clear unknown')
assert(render()=='')
print('Native activity priority HUD semantics passed')
