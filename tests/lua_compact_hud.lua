-- The three HUD lines (Goal, Action, Destination) from the production block.
local file=assert(io.open('addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua','r'))
local src=file:read('*a');file:close()
local code=assert(src:match('%-%- BEGIN HUD LINES\n(.-)\n%-%- END HUD LINES'))
local env={}
local factory=assert(loadstring([[
local E=...
return function()
    local hudPhase,hudQuestId,hudQuestName,selectedPriority='idle',0,'',''
    local hudTravelKind,hudTravelName,hudActivity='','',''
    local hudDestination=nil
    local hudWorkKind,hudWorkDone,hudWorkTotal,hudWorkSince,hudWorkAt='',0,0,0,0
    local workLabels={routes='Searching alternate firing positions'}
    local tacticalLabels={assess='Assessing nearby enemies and linked pull'}
    local function travelActionLabel(kind,target)
        if kind=='npc' then return 'Navigating to '..target end
        if kind=='enemies' then return 'Navigating to quest enemies' end
    end
    local LootFrame={IsShown=function() return E.loot end}
    local ClassTrainerFrame=nil
    local function UnitIsDeadOrGhost() return false end
    local function UnitIsGhost() return false end
    local function UnitCastingInfo() return E.casting end
    local function UnitChannelInfo() return nil end
    local function UnitAffectingCombat() return E.combat end
    local function UnitHealth() return E.health or 100 end
    local function UnitHealthMax() return 100 end
    local function GetUnitSpeed() return E.speed or 0 end
    local function GetTime() return E.time or 0 end
]]..code..[[
    return function(set)
        if set.phase then hudPhase=set.phase end
        if set.quest then hudQuestId,hudQuestName=set.quest[1],set.quest[2] end
        if set.priority then selectedPriority=set.priority end
        if set.travel then hudTravelKind,hudTravelName=set.travel[1],set.travel[2] or '' end
        if set.dest~=nil then hudDestination=set.dest or nil end
        if set.work then hudWorkKind,hudWorkDone,hudWorkTotal,hudWorkSince,hudWorkAt=unpack(set.work) end
        return hudGoal(),(hudAction()),hudDestinationText()
    end
end
]]))
local view=factory(env)()

local g,a,d=view({})
assert(g=='Choosing the next goal' and a=='Standing by' and d=='Destination: none, staying here',d)

g,a,d=view({phase='turnin',quest={438,'The Decrepit Ferry'},travel={'npc','Corpse Laden Boat'},
            dest={x=689,y=995,z=33,yards=52}})
assert(g=='Turn in: The Decrepit Ferry',g)
assert(a=='Navigating to Corpse Laden Boat',a)
assert(d=='Destination: Corpse Laden Boat - 52 yd - (689, 995, 33)',d)

-- In a fight the destination stays on screen.
env.combat=true
g,a,d=view({})
assert(a=='Fighting' and d=='Destination: Corpse Laden Boat - 52 yd - (689, 995, 33)')
env.casting='Frostbolt'
assert(select(2,view({}))=='Casting Frostbolt')
env.combat,env.casting=false,nil

-- A get-ready reason is the goal while it lasts.
g=view({priority='4 Get ready: Buy potions | start ~640 yd'})
assert(g=='Get ready: Buy potions',g)
g,a=view({priority='3 Recover: Restore health, mana and buffs',travel={''}})
assert(g=='Recover: Restore health, mana and buffs' and a=='Eating and drinking',g..' / '..a)

-- Stationary work shows its count and age on the action line.
env.time=40
g,a=view({priority='',phase='hunt',quest={424,"Arugal's Folly"},work={'routes',3,8,10,38}})
assert(g=="Objectives: Arugal's Folly" and a=='Searching alternate firing positions (3/8, 30s)',a)
a=select(2,view({work={'routes',3,8,10,20}}))
assert(a=='Searching alternate firing positions (3/8, 30s) - no script update for 20s',a)

-- Coordinates without a name, and a name without coordinates.
g,a,d=view({work={'',0,0,0,0},travel={'enemies'},dest=false})
assert(d=="Destination: Arugal's Folly enemies",d)
d=select(3,view({travel={''},dest={x=1,y=-2,z=3}}))
assert(d=='Destination: (1, -2, 3)',d)
print('Compact HUD lines passed')
