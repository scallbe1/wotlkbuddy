local f=assert(io.open('addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua','r'))
local src=f:read('*a'); f:close()
local code=assert(src:match('%-%- BEGIN PROFESSIONS\n(.-)%-%- END PROFESSIONS'))
SlashCmdList={}
local combat,dead,shown,line=false,false,false,'First Aid'
local cast,made,bought,closed={}, {}, {}, 0
UnitGUID=function(u) return u=='target' and '0xF130000959000001' or '0x0000000000000001' end
UnitAffectingCombat=function() return combat end
UnitIsDeadOrGhost=function() return dead end
UnitCastingInfo=function() end UnitChannelInfo=function() end
UnitCharacterPoints=function() return 0,1 end
GetNumSkillLines=function() return 3 end
GetSkillLineInfo=function(i)
    if i==1 then return 'Professions',1 end
    if i==2 then return 'Herbalism',nil,nil,54,0,0,75 end
    return 'Alchemy',nil,nil,12,0,0,75
end
local bags={[765]=9,[2447]=4,[3371]=5}
GetItemCount=function(id) return bags[id] or 0 end
TradeSkillFrame={IsShown=function() return shown end}
GetTradeSkillLine=function() return line end
GetNumTradeSkills=function() return 3 end
GetTradeSkillInfo=function(i) if i==1 then return 'Potions','header',0 end return 'x','optimal',i==3 and 4 or 0 end
GetTradeSkillItemLink=function(i) return i==2 and '|Hitem:858:0|h' or '|Hitem:118:0|h' end
DoTradeSkill=function(i,n) table.insert(made,i..'x'..n) end
CloseTradeSkill=function() closed=closed+1; shown=false end
CastSpellByName=function(n) table.insert(cast,n); shown=true; line=n end
local row=assert(loadstring(code..'\nreturn professionRow'))()
GetSpellInfo=function(n) return n=='Teleport: Undercity' and n or nil end
IsSpellKnown=function(id) return id==3567 end
local tail='\t4\t9\t0\t0\t0\t0\t0\t0\t5\t0\t0\t0\t0\t0\t0\t3'
assert(row()=='PR\t54\t75\t12\t75\t1\t0\t-1'..tail, row())
local brew=SlashCmdList.WOTLKBUDDYBREW
brew('1 5'); assert(#made==0,'brewed with the window closed')
combat=true; brew('open'); assert(#cast==0); combat=false
brew('open'); assert(cast[1]=='Alchemy')
assert(row()=='PR\t54\t75\t12\t75\t1\t1\t3'..tail, row())
brew('1 20'); assert(made[1]=='3x4','more than the bags can pay for')
brew('2 3'); brew('3 1'); brew('1 21'); brew('1 0'); brew('junk'); assert(#made==1)
brew('close'); assert(closed==1)
assert(row()=='PR\t54\t75\t12\t75\t1\t0\t3'..tail,'learned recipes are forgotten when the window closes')
-- vials: packs of five from the targeted seller only
local cash,price,quantity,stock=100,20,5,-1
MerchantFrame={selectedTab=1,IsShown=function() return true end}
GetMerchantNumItems=function() return 2 end
GetMerchantItemLink=function(i) return i==1 and '|Hitem:3857:0|h' or '|Hitem:3371:0|h' end
GetMerchantItemInfo=function() return 'Empty Vial',nil,price,quantity,stock,true,nil end
GetMoney=function() return cash end
BuyMerchantItem=function(i,n) assert(n==nil); table.insert(bought,i) end
local buy=SlashCmdList.WOTLKBUDDYBUYVIALS
buy('3371 2393 3'); assert(#bought==3 and bought[1]==2)
buy('3371 2394 1'); buy('3857 2393 1'); buy('3371 2393 6'); buy('3371 2393 0'); buy('')
price=41; buy('3371 2393 1'); price=20
quantity=1; buy('3371 2393 1'); quantity=5
stock=3; buy('3371 2393 1'); stock=-1
combat=true; buy('3371 2393 1'); combat=false
assert(#bought==3,'an unverified vial purchase went through')
-- teleport runes come singly and cost ten silver
GetMerchantItemLink=function(i) return i==2 and '|Hitem:17031:0|h' or '|Hitem:3857:0|h' end
cash,price,quantity=9000,1000,1
buy('17031 2393 5'); assert(#bought==8)
price=1001; buy('17031 2393 1'); price,quantity=1000,5; buy('17031 2393 1'); quantity=1
cash=4000; buy('17031 2393 5'); assert(#bought==8,'an unverified rune purchase went through')
IsSpellKnown,GetSpellInfo=nil,nil; assert(row():match('\t0$'),'a client without the calls knows no teleport')
print('Professions row, brewing and vial guards verified')
