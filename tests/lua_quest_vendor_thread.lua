local f=assert(io.open('addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua','r'))
local src=f:read('*a'); f:close()
local code=assert(src:match('%-%- BEGIN VERIFIED QUEST VENDOR PURCHASE\n(.-)%-%- END VERIFIED QUEST VENDOR PURCHASE'))
local count,price,stock,quantity,cash,combat,dead,extended=0,10,-1,1,20,false,false,false
local guid='0xF130000846000001'
local links={'|Hitem:2324:0|h[Dye]|h','|Hitem:2320:0|h[Coarse Thread]|h'}
local buys={}
SlashCmdList={}
MerchantFrame={selectedTab=1,IsShown=function() return true end}
UnitAffectingCombat=function() return combat end
UnitIsDeadOrGhost=function() return dead end
UnitGUID=function() return guid end
GetItemCount=function() return count end
GetMoney=function() return cash end
GetMerchantNumItems=function() return #links end
GetMerchantItemLink=function(i) return links[i] end
GetMerchantItemInfo=function() return 'Coarse Thread',nil,price,quantity,stock,true,extended end
BuyMerchantItem=function(i,n) table.insert(buys,{i,n}) end
assert(loadstring('local trackedQuestItemId=2320\n'..code))()
local run=SlashCmdList.WOTLKBUDDYBUYTHREAD
local ok='2320 2118 10'
run(ok)
assert(#buys==1 and buys[1][1]==2 and buys[1][2]==1)
run('2324 2118 10')
price=11; run(ok); price=10
quantity=2; run(ok); quantity=1
stock=0; run(ok); stock=-1
extended=true; run(ok); extended=false
cash=9; run(ok); cash=20
combat=true; run(ok); combat=false
dead=true; run(ok); dead=false
guid='0xF130000847000001'; run(ok); guid='0xF130000846000001'
MerchantFrame.selectedTab=2; run(ok); MerchantFrame.selectedTab=1
links[3]=links[2]; run(ok); links[3]=nil
run('unexpected'); run('')
assert(#buys==1,'unsafe purchase was authorized')
print('Quest vendor purchase guards verified')
