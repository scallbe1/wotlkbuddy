-- Run the production merchant candidate encoder under Lua 5.1.
local f=assert(io.open('addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua','r'))
local src=f:read('*a'); f:close()
local block=assert(src:match('%-%- BEGIN MERCHANT CANDIDATE BATCH\n(.-)    %-%- END MERCHANT CANDIDATE BATCH'))
local scan=assert(loadstring('return function(CAPACITY, payloadBytes, listLast)\nlistLast = listLast or {}\n' ..
    [[
    local weaponSkills={}
    local lines={}
    local function safe(value, n) return string.sub(tostring(value or ''),1,n) end
    local function appendLine(line)
        payloadBytes=payloadBytes+#line+1
        assert(payloadBytes<=CAPACITY-20,'merchant batch exceeded capacity')
        lines[#lines+1]=line
    end
    ]] .. block .. '\nreturn lines\nend'))()

local visible=true
MerchantFrame={IsShown=function() return visible end,selectedTab=1}
GetContainerNumSlots=function(bag) return bag==0 and 5 or 0 end
GetContainerItemLink=function(bag,slot) return 'item:'..(1000+slot) end
GetContainerItemInfo=function(bag,slot) return 'texture',1,slot==5 end
GetContainerItemQuestInfo=function(bag,slot) return slot==4 end
GetItemInfo=function(link)
    if link=='item:1001' then return nil end -- unresolved slot
    return 'known',link,0,1,0,'Miscellaneous','Junk',1,'','texture',3
end

local rows=scan(2048,0)
assert(rows[1]=='M\t1\t2\t1',table.concat(rows,'|'))
assert(rows[2]:match('^D\t0\t2\t1002\t'))
assert(rows[3]:match('^D\t0\t3\t1003\t'))
assert(#rows==3,'quest, locked and unresolved slots must remain excluded')

-- Space for one candidate, not both. Same stable first slot, no truncation.
local limited=scan(20+12+#rows[2]+1,0)
assert(limited[1]=='M\t1\t1\t1')
assert(limited[2]==rows[2] and #limited==2)

-- What he keeps goes last, so the next one is listed in the same space
-- (live 20261225-043841: potions filled the frame and hid the rest).
local past=scan(20+12+#rows[2]+1,0,{[1002]=true})
assert(past[1]=='M\t1\t1\t1' and past[2]==rows[3],table.concat(past,'|'))
local both=scan(2048,0,{[1002]=true})
assert(both[2]==rows[3] and both[3]==rows[2],'kept rows are still listed when there is room')

-- Never authorize a live batch if even its first candidate cannot fit.
assert(scan(32,0)[1]=='M\t0\t0\t1')

-- Away from a merchant an unresolved slot or a list too long for the frame
-- (live 20261224-214306: bags nearly full) must not read as nothing to sell.
visible=false
local away=scan(2048,0)
assert(away[1]=='M\t1\t2\t0' and #away==3,table.concat(away,'|'))
local few=scan(120+12+#rows[2]+1,0)
assert(few[1]=='M\t1\t1\t0' and #few==2)
local slots,quest,info=GetContainerNumSlots,GetContainerItemQuestInfo,GetItemInfo
GetContainerNumSlots=function(bag) return 20 end
GetContainerItemQuestInfo=function() return false end
GetContainerItemInfo=function(bag,slot) return 'texture',1,false end
GetContainerItemLink=function(bag,slot) return 'item:'..(2000+bag*20+slot) end
GetItemInfo=function(link)
    local id=tonumber(link:match('%d+'))
    return 'known',link,0,1,0,'Miscellaneous','Junk',1,'','texture',id
end
local full=scan(6894,0)
assert(full[1]=='M\t1\t24\t0' and #full==25)
assert(full[2]:match('\t2100\t1\t0\t2100\t'),'the most valuable first: '..full[2])
-- A ring is sold like any other piece; a trinket is not.
GetContainerNumSlots=function(bag) return bag==0 and 2 or 0 end
GetItemInfo=function(link)
    return 'known',link,2,1,0,'Armor','Miscellaneous',1,
        link=='item:2001' and 'INVTYPE_FINGER' or 'INVTYPE_TRINKET','texture',3
end
local ring=scan(2048,0)
assert(ring[1]=='M\t1\t1\t0' and ring[2]:match('INVTYPE_FINGER'))
-- A wand is scored now, so a worse one than he wears can go.
GetItemInfo=function(link) return 'known',link,2,1,0,'Weapon','Wands',1,'INVTYPE_RANGEDRIGHT','texture',3 end
assert(scan(2048,0)[2]:match('INVTYPE_RANGEDRIGHT'))
GetContainerNumSlots,GetContainerItemQuestInfo,GetItemInfo=slots,quest,info
visible=true
MerchantFrame.selectedTab=2
assert(scan(2048,0)[1]=='M\t0\t0\t1','buyback tab must remain blocked')
MerchantFrame.selectedTab=1
GetContainerItemQuestInfo=nil
assert(scan(2048,0)[1]=='M\t0\t0\t1','missing quest API must remain blocked')
print('Merchant candidate batch regressions passed')
