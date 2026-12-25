-- Run the production gear scan under Lua 5.1: rings, necklaces and trinkets.
local f=assert(io.open('addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua','r'))
local src=f:read('*a'); f:close()
local a=assert(src:find('    local armorSlots = {',1,true))
local b=assert(src:find('    local mainGear = ',a,true))
local scan=assert(loadstring('return function()\n' ..
    'local function safe(v,n) return string.sub(tostring(v or ""),1,n) end\n' ..
    'local function resolveSpellbook() return 0 end\n' ..
    src:sub(a,b-1) .. '\nreturn rows, gearComplete\nend'))()

-- id: equip slot, item level, spirit
local items={[1]={'INVTYPE_FINGER',20,4},[2]={'INVTYPE_FINGER',18,2},[3]={'INVTYPE_FINGER',22,3},
             [4]={'INVTYPE_NECK',15,1},[5]={'INVTYPE_TRINKET',30,0},[6]={'INVTYPE_SHIELD',20,9}}
local worn,bags={}, {}
GetItemInfo=function(link)
    local id=tonumber(link:match('%d+')); local it=items[id]
    return 'item'..id,link,2,it[2],10,'Armor',it[1]=='INVTYPE_SHIELD' and 'Shields' or 'Miscellaneous',1,it[1],'t',9
end
GetItemStats=function(link) return {ITEM_MOD_SPIRIT_SHORT=items[tonumber(link:match('%d+'))][3]} end
IsEquippableItem=function() return true end
GetInventoryItemLink=function(_,slot) return worn[slot] and 'item:'..worn[slot] end
GetContainerNumSlots=function(bag) return bag==0 and 8 or 0 end
GetContainerItemLink=function(_,slot) return bags[slot] and 'item:'..bags[slot] end

local function slots()
    local found={}
    local rows,complete=scan()
    assert(complete==1)
    for _,row in ipairs(rows) do
        local id,slot=row:match('^U\t%d+\t%d+\t(%d+)\t(%d+)\t')
        if id then found[tonumber(id)]=tonumber(slot) end
        local at,on=row:match('^W\t(%d+)\t(%d+)\t')
        if at then assert(worn[tonumber(at)]==tonumber(on)) end
    end
    return found
end
bags={3,4,5,6}
local s=slots()
assert(s[3]==11 and s[4]==2 and s[5]==13 and s[6]==nil,'empty slots first; no shields')
worn={[11]=1}
assert(slots()[3]==12,'the empty second finger')
worn={[11]=1,[12]=2}
assert(slots()[3]==12,'the weaker ring is on the second finger')
worn={[11]=2,[12]=1}
assert(slots()[3]==11,'the weaker ring is on the first finger')
items[7]={'INVTYPE_FINGER',20,-3}     -- Ring of Scorn: a score below nothing
worn={[11]=7}
assert(slots()[3]==12,'the empty finger before the bad ring')
worn={[11]=1,[12]=7}
assert(slots()[3]==12,'the bad ring is replaced')
print('Jewellery scan passed')
