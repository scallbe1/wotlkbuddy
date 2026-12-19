-- Run the production '/wbtbuygear' handler under Lua 5.1 against a mock shop.
local f=assert(io.open('addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua','r'))
local src=f:read('*a'); f:close()
local block=assert(src:match('%-%- BEGIN VERIFIED ARMOR PURCHASE\n(.-)%-%- END VERIFIED ARMOR PURCHASE'))
SlashCmdList={}
assert(loadstring(block))()
local buy=SlashCmdList['WOTLKBUDDYBUYGEAR']

local shop={{id=3590,price=578,stock=-1,usable=true,req=12},
            {id=4786,price=1393,stock=1,usable=true,req=15},
            {id=4781,price=2735,stock=0,usable=true,req=15}}
local money,bought,level,combat=10868,{},15,false
MerchantFrame={IsShown=function() return true end,selectedTab=1}
UnitAffectingCombat=function() return combat end
UnitIsDeadOrGhost=function() return false end
UnitGUID=function() return '0xF130000DE2000ABC' end
UnitLevel=function() return level end
GetMoney=function() return money end
GetMerchantNumItems=function() return #shop end
GetMerchantItemLink=function(i) return 'item:'..shop[i].id..':0' end
GetMerchantItemInfo=function(i) local s=shop[i]; return 'name','tex',s.price,1,s.stock,s.usable,false end
GetItemInfo=function(link)
    for _,s in ipairs(shop) do if link=='item:'..s.id..':0' then return 'n',link,1,17,s.req end end
end
IsEquippableItem=function() return true end
BuyMerchantItem=function(i,n) assert(n==1); bought[#bought+1]=shop[i].id; money=money-shop[i].price end

buy('3590 578 0xF130000DE2000ABC 2500')
assert(#bought==1 and bought[1]==3590,'exact item at exact price')
buy('3590 500 0xF130000DE2000ABC 2500')            -- dearer than the stated maximum
buy('4781 2735 0xF130000DE2000ABC 2500')           -- sold out
buy('4786 1393 0xF130000DE2000DEF 2500')           -- another merchant targeted
buy('4786 1393 0xF130000DE2000ABC 9000')           -- would break the reserve
level=14; buy('4786 1393 0xF130000DE2000ABC 2500') -- level too low
level=15; combat=true; buy('4786 1393 0xF130000DE2000ABC 2500')
assert(#bought==1,'no purchase outside the verified conditions')
combat=false; buy('4786 1393 0xF130000DE2000ABC 2500')
assert(#bought==2 and bought[2]==4786)
shop[1].price=549                                    -- Honored discount: 578c listed, 549c charged
buy('3590 578 0xF130000DE2000ABC 2500')
assert(#bought==3 and bought[3]==3590,'a discounted price is within the maximum')
print('armor purchase ok')
