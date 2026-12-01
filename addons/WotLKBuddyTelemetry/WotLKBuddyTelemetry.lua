-- WotLKBuddy v0.3 read-only client telemetry; compatible with WoW 3.3.5a Lua 5.1.
-- Exports a checksum-validated, versioned byte stream as RGB pixels above center-right.
-- Does not execute movement, combat, chat, quests, or privileged APIs.

local SIDE = 4
local COLS = 48
local ROWS = 32
local CAPACITY = (COLS * ROWS - 6) * 3
local MAGIC = {{255, 0, 255}, {0, 255, 255}, {255, 255, 0}, {0, 0, 0}}
local canvas = CreateFrame('Frame', 'WotLKBuddyTelemetryFrame', UIParent)
canvas:SetWidth(COLS * SIDE)
canvas:SetHeight(ROWS * SIDE)
canvas:SetScale(1 / UIParent:GetEffectiveScale())
-- Position away from lower-left action bars/chat and upper-right minimap/tooltips.
-- A fixed horizontal offset from screen centre keeps the grid within the viewport.
canvas:ClearAllPoints()
canvas:SetPoint('TOP', UIParent, 'TOP', 220, -20)
canvas:SetFrameStrata('TOOLTIP')
canvas:EnableMouse(false)

local pixels = {}
local previous = {}
for n = 1, COLS * ROWS do
    local texture = canvas:CreateTexture(nil, 'ARTWORK')
    texture:SetWidth(SIDE)
    texture:SetHeight(SIDE)
    local col = (n - 1) % COLS
    local row = math.floor((n - 1) / COLS)
    texture:SetPoint('TOPLEFT', canvas, 'TOPLEFT', col * SIDE, -row * SIDE)
    texture:SetTexture(0, 0, 0, 1)
    pixels[n] = texture
end

local function setPixel(index, r, g, b)
    local old = previous[index]
    if old and old[1] == r and old[2] == g and old[3] == b then return end
    pixels[index]:SetTexture(r / 255, g / 255, b / 255, 1)
    previous[index] = {r, g, b}
end

local function safe(value, maxLength)
    if value == nil then return '' end
    local s = tostring(value)
    s = string.gsub(s, '[\r\n\t]', ' ')
    return string.sub(s, 1, maxLength or 100)
end

-- Verify the actual 1-0 key -> main action-button association.
-- GetBindingKey may report two alternatives; GetBindingAction is a
-- separate read-only lookup when available. Neither guesses WoW settings.
-- BEGIN ACTIONBAR BINDING HELPER
local function slotHasDigitBinding(slot)
    local key = slot == 10 and '0' or tostring(slot)
    local action = 'ACTIONBUTTON' .. tostring(slot)
    if GetBindingAction and GetBindingAction(key) == action then
        return true
    end
    if GetBindingKey then
        local first, second = GetBindingKey(action)
        return first == key or second == key
    end
    return false
end

-- END ACTIONBAR BINDING HELPER

-- WotLK 3.3.5 completion history is a server response. Query it rather than
-- assuming an absent journal entry means a completed quest.
local completionCache = nil
local recentlyObservedQuestIds = {}
local lastCompletionQuery = -10
local completionRefreshUntil = 0
local function queryCompletions()
    if QueryQuestsCompleted and (GetTime() - lastCompletionQuery >= 1) then
        lastCompletionQuery = GetTime()
        pcall(QueryQuestsCompleted)
    end
end
local questHistoryFrame = CreateFrame('Frame')
questHistoryFrame:RegisterEvent('QUEST_QUERY_COMPLETE')
questHistoryFrame:RegisterEvent('QUEST_FINISHED')
questHistoryFrame:RegisterEvent('QUEST_LOG_UPDATE')
questHistoryFrame:RegisterEvent('PLAYER_ENTERING_WORLD')
questHistoryFrame:SetScript('OnEvent', function(_, event)
    if event == 'QUEST_QUERY_COMPLETE' then
        if GetQuestsCompleted then
            local supplied = {}
            local ok, flags = pcall(GetQuestsCompleted, supplied)
            if not ok then ok, flags = pcall(GetQuestsCompleted) end
            if ok then
                if type(flags) == 'table' then completionCache = flags
                elseif next(supplied) then completionCache = supplied end
            end
        end
    else
        -- QUEST_FINISHED can precede the journal/server history update. A
        -- throttled refresh window prevents a stale cache on direct chains.
        completionRefreshUntil = GetTime() + 20
        queryCompletions()
    end
end)

-- The controller can request ONE exact quest-item inventory count. The
-- addon does not choose items or perform any actions; it only observes bags.
-- Read-only requested class spellbook and talent probes (no game actions).
local observedAbilityName = ''
local observedAbilityUntil = 0
SLASH_WOTLKBUDDYABILITY1 = '/wbtability'
SlashCmdList['WOTLKBUDDYABILITY'] = function(message)
    local value = safe(message or '', 48)
    if value ~= '' and string.match(value, '^[%a :]+$') then
        observedAbilityName = value
        observedAbilityUntil = GetTime() + 12
    else
        observedAbilityName = ''
        observedAbilityUntil = 0
    end
end

local observedTalentName = ''
SLASH_WOTLKBUDDYTALENT1 = '/wbttalent'
SlashCmdList['WOTLKBUDDYTALENT'] = function(message)
    local value = safe(message or '', 48)
    if value ~= '' and string.match(value, '^[%a :]+$') then
        observedTalentName = value
    else
        observedTalentName = ''
    end
end

-- First Aid recipes are tradeskills, not ordinary spellbook actions.
-- Only explicit keyboard commands may open, create one bandage, or close.
local bandageRanks = {[1251]=1,[2581]=2,[3530]=3,[3531]=4,[6450]=5,[6451]=6,
    [8544]=7,[8545]=8,[14529]=9,[14530]=10,[21990]=11,[21991]=12,[34721]=13,[34722]=14}
local firstAidRank = -1
local firstAidOwner = nil
local function firstAidVisible()
    return TradeSkillFrame and TradeSkillFrame:IsShown() and GetTradeSkillLine
        and GetTradeSkillLine() == 'First Aid'
end
local function firstAidRecipes()
    local best, available = 0, {}
    if not firstAidVisible() or not GetNumTradeSkills or not GetTradeSkillItemLink
            or not GetTradeSkillInfo then return -1, available end
    for i=1,GetNumTradeSkills() do
        local _,kind,count = GetTradeSkillInfo(i)
        local link = kind ~= 'header' and GetTradeSkillItemLink(i)
        local id = link and tonumber(string.match(link,'item:(%d+)'))
        local rank = id and bandageRanks[id]
        if rank then
            best=math.max(best,rank)
            if tonumber(count) and count>0 then available[rank]=i end
        end
    end
    return best>0 and best or -1, available
end
SLASH_WOTLKBUDDYCRAFT1 = '/wbtcraft'
SlashCmdList['WOTLKBUDDYCRAFT'] = function(message)
    if message == 'close' then
        if firstAidVisible() and CloseTradeSkill then CloseTradeSkill() end
        return
    end
    if UnitAffectingCombat('player') or UnitIsDeadOrGhost('player') or
            (InCombatLockdown and InCombatLockdown()) then return end
    if message == 'open' then
        if TradeSkillFrame and TradeSkillFrame:IsShown() and not firstAidVisible() then return end
        if not firstAidVisible() then CastSpellByName('First Aid') end
        return
    end
    local rank=tonumber(message)
    if not rank or rank~=math.floor(rank) or rank<1 or rank>14 or not firstAidVisible()
            or UnitCastingInfo('player') or UnitChannelInfo('player') then return end
    local best,available=firstAidRecipes()
    if rank==best and available[rank] and DoTradeSkill then
        DoTradeSkill(available[rank],1)
    end
end

local trackedQuestItemId = 0
SLASH_WOTLKBUDDYTRACK1 = '/wbttrack'
SlashCmdList['WOTLKBUDDYTRACK'] = function(message)
    local id = tonumber(message or '')
    if not id or id ~= math.floor(id) or id < 0 or id > 999999 then return end
    trackedQuestItemId = id
end

-- BEGIN VERIFIED QUEST VENDOR PURCHASE
-- Only this exact server-validated, single-unit purchase is authorized.
SLASH_WOTLKBUDDYBUYTHREAD1 = '/wbtbuythread'
SlashCmdList['WOTLKBUDDYBUYTHREAD'] = function(message)
    if message ~= '' or trackedQuestItemId ~= 2320 or
            UnitAffectingCombat('player') or UnitIsDeadOrGhost('player') or
            (InCombatLockdown and InCombatLockdown()) or
            not (MerchantFrame and MerchantFrame:IsShown()) or
            not (GetMerchantNumItems and GetMerchantItemInfo and GetMerchantItemLink
                 and GetItemCount and BuyMerchantItem and GetMoney) then return end
    if MerchantFrame.selectedTab and MerchantFrame.selectedTab ~= 1 then return end
    local guid = UnitGUID('target') or ''
    if not string.match(guid, '^0x[Ff]130%x%x%x%x%x%x%x%x%x%x%x%x$') or
            tonumber(string.sub(guid,7,12),16) ~= 2118 or
            GetItemCount(2320,false) ~= 0 then return end
    local chosen, count = nil, 0
    for i=1,math.min(120,GetMerchantNumItems() or 0) do
        local link=GetMerchantItemLink(i)
        if type(link)=='string' and tonumber(string.match(link,'item:(%d+)'))==2320 then
            count=count+1
            local name, _, price, quantity, stock, _, extended=GetMerchantItemInfo(i)
            if name=='Coarse Thread' and type(price)=='number' and price>0 and price<=10
                    and quantity==1 and (stock==-1 or (type(stock)=='number' and stock>=1))
                    and not extended and GetMoney()>=price then chosen=i end
        end
    end
    if count==1 and chosen then BuyMerchantItem(chosen,1) end
end
-- END VERIFIED QUEST VENDOR PURCHASE

-- BEGIN VERIFIED EQUIPMENT BINDING
local pendingEquipBind
local function equipmentPopup()
    local found=0
    for i=1,(STATICPOPUP_NUMDIALOGS or 4) do
        local popup=_G['StaticPopup' .. i]
        local button=_G['StaticPopup' .. i .. 'Button1']
        if popup and popup:IsShown() then
            if found~=0 or i>4 or not button or not button:IsEnabled() or
                    (popup.which~='EQUIP_BIND' and popup.which~='AUTOEQUIP_BIND') then
                return -1
            end
            found=i
        end
    end
    return found
end
local function safeEquipState()
    return not UnitIsDeadOrGhost('player') and not UnitAffectingCombat('player') and
        not (InCombatLockdown and InCombatLockdown())
end
local equipSlots={[1]=true,[3]=true,[5]=true,[6]=true,[7]=true,[8]=true,
                  [9]=true,[10]=true,[15]=true,[16]=true}
SLASH_WOTLKBUDDYEQUIP1='/wbtequip'
SlashCmdList['WOTLKBUDDYEQUIP']=function(message)
    local bag,slot,id,inv=string.match(message or '', '^(%d+) (%d+) (%d+) (%d+)
SLASH_WOTLKBUDDYREPAIR1 = '/wbtrepair'
SlashCmdList['WOTLKBUDDYREPAIR'] = function(message)
    local entry,budget=string.match(message or '', '^(%d+) (%d+)$')
    entry,budget=tonumber(entry),tonumber(budget)
    if not entry or entry<1 or entry>=16777216 or not budget or
            budget<1 or budget>1000000 or UnitIsDeadOrGhost('player') or
            UnitAffectingCombat('player') or (InCombatLockdown and InCombatLockdown()) or
            not (MerchantFrame and MerchantFrame:IsShown()) or
            not (CanMerchantRepair and GetRepairAllCost and RepairAllItems and GetMoney) then return end
    if MerchantFrame.selectedTab and MerchantFrame.selectedTab~=1 then return end
    local guid=UnitGUID('target') or ''
    if not string.match(guid,'^0x[Ff]130%x%x%x%x%x%x%x%x%x%x%x%x$') or
            tonumber(string.sub(guid,7,12),16)~=entry then return end
    local capable=CanMerchantRepair()
    if capable~=true and capable~=1 then return end
    local cost,canRepair=GetRepairAllCost()
    if (canRepair==true or canRepair==1) and type(cost)=='number' and
            cost>0 and cost<=budget and cost<=GetMoney() then
        RepairAllItems()
    end
end
-- END VERIFIED EQUIPMENT REPAIR

-- BEGIN SPELLBOOK PROBE HELPER
-- Legacy WotLK clients can expose GetSpellName but lack
-- GetSpellBookItemInfo. Use the exact spellbook slot plus GetSpellLink's
-- spell ID as a fallback; never infer a spell ID from its name alone.
local function resolveSpellbook(name)
    if name == '' then return 0, 0, 'NO_REQUEST', 0 end
    local bookType = BOOKTYPE_SPELL or 'spell'
    if not GetSpellName and not GetSpellInfo then
        return 0, 0, 'NO_NAME_API', 0
    end
    local bestIndex, bestId, matches = 0, 0, 0
    local tabsAvailable = GetNumSpellTabs and GetSpellTabInfo
    local scanned = 0

    local function inspect(index)
        if index < 1 or index > 500 then return end
        local spellName = GetSpellName and GetSpellName(index, bookType)
        if not spellName and GetSpellInfo then
            spellName = GetSpellInfo(index, bookType)
        end
        if spellName ~= name then return end
        matches = matches + 1
        local id = nil
        if GetSpellBookItemInfo then
            local kind, itemId = GetSpellBookItemInfo(index, bookType)
            if (kind == 'SPELL' or kind == 'spell') and
                    type(itemId) == 'number' then
                id = itemId
            end
        end
        local validBookId = type(id) == 'number' and
            id > 0 and id == math.floor(id) and id < 2147483648 and
            GetSpellInfo and GetSpellInfo(id) == name
        if not validBookId and GetSpellLink then
            local link, linkedId = GetSpellLink(index, bookType)
            if type(linkedId) == 'number' then
                id = linkedId
            elseif type(link) == 'string' then
                id = tonumber(string.match(link, '|Hspell:(%d+)'))
            end
        end
        -- A linked or book-item ID must resolve back to the exact spell
        -- name. This prevents placing a wrong spell from a mismatched slot.
        if type(id) == 'number' and id == math.floor(id) and
                id > 0 and id < 2147483648 and GetSpellInfo and
                GetSpellInfo(id) == name then
            bestIndex, bestId = index, id
        end
    end

    if tabsAvailable then
        for tab = 1, math.min(12, GetNumSpellTabs() or 0) do
            local _, _, offset, count = GetSpellTabInfo(tab)
            local first = math.max(1, (offset or 0) + 1)
            local last = math.min(500, (offset or 0) + (count or 0))
            for index = first, last do
                scanned = scanned + 1
                inspect(index)
            end
        end
    end
    -- Some private 3.3.5a builds do not expose usable spell tabs. Search
    -- a bounded number of actual book slots instead (read-only).
    if scanned == 0 or matches == 0 then
        for index = 1, 160 do inspect(index) end
    end
    if bestIndex > 0 then return bestIndex, bestId, 'OK', matches end
    if matches > 0 then return 0, 0, 'NO_ID', matches end
    return 0, 0, 'NO_MATCH', 0
end
-- END SPELLBOOK PROBE HELPER

-- BEGIN ACTION SPELL IDENTITY AUDIT
-- Read-only: an action's numeric GetActionInfo value is NOT treated as
-- an authoritative spell ID on legacy/modified 3.3.5a clients. Compare
-- both a database spell ID and an exact player spellbook slot separately.
-- The icon checks are diagnostic only and never authorize key presses.
local function auditActionIdentity(actionSlot, rawId)
    local function query(func, ...)
        if type(func) ~= 'function' then return nil, nil, nil end
        local ok, a, b, c = pcall(func, ...)
        if not ok then return nil, nil, nil end
        return a, b, c
    end
    local bookType = BOOKTYPE_SPELL or 'spell'
    local rawName, _, rawIcon = query(GetSpellInfo, rawId)
    local bookName, _, bookIcon = query(GetSpellInfo, rawId, bookType)
    if not bookName then
        bookName = query(GetSpellName, rawId, bookType)
    end
    local link, linkedId = query(GetSpellLink, rawId, bookType)
    if type(linkedId) ~= 'number' and type(link) == 'string' then
        linkedId = tonumber(string.match(link, '|Hspell:(%d+)'))
    end
    local itemKind, itemId = query(GetSpellBookItemInfo, rawId, bookType)
    local resolved = 0
    for pass = 1, 2 do
        local candidate = pass == 1 and linkedId or itemId
        if type(candidate) == 'number' and candidate > 0 and
                candidate == math.floor(candidate) and
                candidate < 2147483648 and bookName then
            local candidateName = query(GetSpellInfo, candidate)
            if candidateName == bookName and
                    (candidate == linkedId or itemKind == 'SPELL' or
                     itemKind == 'spell') then
                resolved = candidate
                break
            end
        end
    end
    local actionIcon = query(GetActionTexture, actionSlot)
    local function matchIcon(expected)
        if not actionIcon or not expected then return '-1' end
        return tostring(actionIcon) == tostring(expected) and '1' or '0'
    end
    if not bookIcon and resolved > 0 then
        local _, _, resolvedIcon = query(GetSpellInfo, resolved)
        bookIcon = resolvedIcon
    end
    return rawName or '', bookName or '', resolved,
        matchIcon(rawIcon), matchIcon(bookIcon)
end
-- BEGIN VERIFIED ACTION SPELL RESOLVER
-- On stock clients the raw GetActionInfo value can be a spell database ID.
-- On this actual 3.3.5a client it is a spellBOOK slot, e.g. raw 9 -> 133.
-- Both interpretations must agree with the *visible action icon* and an
-- independently named spell. A conflict or absent icon is not a safe action.
local function resolveActionSpell(actionIndex, rawId)
    if type(rawId) ~= 'number' or rawId < 1 or
            rawId >= 2147483648 or rawId ~= math.floor(rawId) then
        return nil, nil
    end
    local dbName, bookName, bookId, dbIconMatch, bookIconMatch =
        auditActionIdentity(actionIndex, rawId)
    local dbId = dbIconMatch == '1' and dbName ~= '' and rawId or nil
    local slotId = bookIconMatch == '1' and bookName ~= '' and
        type(bookId) == 'number' and bookId > 0 and bookId or nil
    -- Shared spell textures can obscure identity: never choose a winner
    -- when two *different* valid spell IDs both match the icon.
    if dbId and slotId and dbId ~= slotId then
        return nil, nil
    end
    local spellId = slotId or dbId
    local name = slotId and bookName or dbName
    if not spellId or name == '' or not GetSpellInfo then
        return nil, nil
    end
    local ok, authoritativeName = pcall(GetSpellInfo, spellId)
    if not ok or authoritativeName ~= name then
        return nil, nil
    end
    return spellId, name
end
-- END VERIFIED ACTION SPELL RESOLVER

-- END ACTION SPELL IDENTITY AUDIT

-- Observe the actual visible button's action index and tooltip independently
-- of the legacy spellbook-ID interpretation. No action write on other pages.
local barTooltip
local bagTooltip
local bagSizes={}
local function observedBagSize(link)
    if bagSizes[link] then return bagSizes[link] end
    if not bagTooltip then
        local ok,tip=pcall(CreateFrame,'GameTooltip','WotLKBuddyBagSizeTooltip',UIParent,'GameTooltipTemplate')
        if not ok or not tip then return nil end
        bagTooltip=tip
    end
    if not bagTooltip.SetHyperlink then return nil end
    bagTooltip:SetOwner(UIParent,'ANCHOR_NONE')
    bagTooltip:ClearLines()
    local ok=pcall(bagTooltip.SetHyperlink,bagTooltip,link)
    local size
    if ok then
        for i=2,math.min(bagTooltip:NumLines() or 0,12) do
            local row=_G['WotLKBuddyBagSizeTooltipTextLeft'..i]
            local value=row and row:GetText()
            local n=value and tonumber(string.match(value,'^(%d+) Slot Bag$'))
            if n and n>=1 and n<=36 then size=n; break end
        end
    end
    bagTooltip:Hide()
    if size then bagSizes[link]=size end
    return size
end
local managedMageSpells = {
    Fireball=true, Frostbolt=true, ['Fire Blast']=true,
    ['Arcane Intellect']=true, ['Frost Armor']=true,
    Polymorph=true, ['Frost Nova']=true
}
local function visibleBarIdentity(button)
    if not GetActionBarPage or GetActionBarPage() ~= 1 then return nil end
    local frame = _G['ActionButton' .. button]
    if not frame or not GetActionInfo then return nil end
    if GetBonusBarOffset and GetBonusBarOffset()~=0 then return nil end
    -- Empty HD buttons can be hidden and have action=0/nil after PickupAction.
    -- Verify the logical page-one slot independently before requiring a visible icon.
    local baseKind,baseId=GetActionInfo(button)
    if (not baseKind or baseKind=='empty') and (not baseId or baseId==0) and
            (not HasAction or not HasAction(button)) and frame.GetID and frame:GetID()==button then
        local assigned=tonumber(frame.action)
        local attribute=frame.GetAttribute and tonumber(frame:GetAttribute('action'))
        if (not assigned or assigned==0 or assigned==button) and
                (not attribute or attribute==0 or attribute==button) then
            return 'empty',0,''
        end
    end
    if not frame:IsShown() then return nil end
    local actual = tonumber(frame.action)
    if frame.GetAttribute then
        local value=tonumber(frame:GetAttribute('action'))
        if value and actual and value~=actual then return nil end
        actual=actual or value
    end
    if ActionButton_GetPagedID then
        local ok,value=pcall(ActionButton_GetPagedID,frame)
        value=ok and tonumber(value) or nil
        if value and actual and actual~=value then return nil end
        actual=actual or value
    end
    if not actual and frame.GetID and frame:GetID()==button and
            (not GetBonusBarOffset or GetBonusBarOffset()==0) then actual=button end
    if actual~=button then return nil end
    local kind, rawId = GetActionInfo(actual)
    if not kind then return 'empty', 0, '' end
    if kind == 'item' and type(rawId)=='number' and rawId>0 and GetItemInfo then
        local name,_,_,_,_,itemType,subtype=GetItemInfo(rawId)
        if name and itemType=='Consumable' and subtype=='Food & Drink' then
            return 'fooddrink', rawId, name
        end
    end
    if kind ~= 'spell' then return kind, 0, '' end
    if not barTooltip then
        local ok, tip = pcall(CreateFrame,'GameTooltip','WotLKBuddyBarIdentityTooltip',UIParent,'GameTooltipTemplate')
        if not ok then return nil end
        barTooltip = tip
    end
    if not barTooltip.SetAction then return nil end
    barTooltip:SetOwner(UIParent,'ANCHOR_NONE')
    barTooltip:ClearLines()
    local ok = pcall(barTooltip.SetAction,barTooltip,actual)
    local line = _G['WotLKBuddyBarIdentityTooltipTextLeft1']
    local shown = ok and line and line:GetText() or nil
    local right=_G['WotLKBuddyBarIdentityTooltipTextRight1']
    local rank=right and right:GetText() or nil
    barTooltip:Hide()
    if not shown or shown=='' then return nil end
    -- The tooltip is independent of the raw DB-ID vs book-slot ambiguity.
    -- Match its name and (when available) rank against both icon-audited IDs.
    local dbName,bookName,bookId,dbOK,bookOK=auditActionIdentity(actual,rawId)
    local ids={}
    local function candidate(id,name,iconOK)
        if type(id)~='number' or id<=0 or name~=shown or iconOK~='1' then return end
        local n,r=GetSpellInfo(id)
        if n==shown and (not rank or rank=='' or not string.find(rank,'Rank',1,true) or r==rank) then ids[id]=true end
    end
    candidate(rawId,dbName,dbOK)
    candidate(bookId,bookName,bookOK)
    local chosen,count=nil,0
    for id in pairs(ids) do chosen=id;count=count+1 end
    if count~=1 then return nil end
    return 'spell',chosen,shown
end
local barEditEnabled = false
SLASH_WOTLKBUDDYBAR1 = '/wbtbar'
SlashCmdList['WOTLKBUDDYBAR'] = function(message)
    -- Commands come from the explicitly enabled keyboard controller.
    if UnitAffectingCombat('player') or UnitIsDeadOrGhost('player') then return end
    if message == 'inspect' then barEditEnabled = true; return end
    local op,b,sid,newId=string.match(message,'^(%a+) (%d+) (%d+) (%d+)$')
    if not op then op,b,sid=string.match(message,'^(%a+) (%d+) (%d+)$') end
    local button, spellId = tonumber(b), tonumber(sid)
    if not barEditEnabled or not button or button<1 or button>10 or not spellId
            or spellId<1 or not GetCursorInfo or GetCursorInfo() then return end
    local kind, observedId, name = visibleBarIdentity(button)
    if op == 'clear' and kind=='fooddrink' and observedId==spellId and PickupAction and ClearCursor then
        PickupAction(button)
        ClearCursor()
    elseif op == 'clear' and kind == 'spell' and observedId == spellId then
        -- Only remove an unwanted spell or an independently verified duplicate.
        local duplicate = false
        for i=1,10 do
            if i~=button then
                local k,id,n=visibleBarIdentity(i)
                if k=='spell' and n==name and slotHasDigitBinding(i) then duplicate=true end
            end
        end
        if (not managedMageSpells[name] or duplicate) and PickupAction and ClearCursor then
            PickupAction(button)
            ClearCursor()
        end
    elseif op=='upgrade' and kind=='spell' and observedId==spellId and managedMageSpells[name] and slotHasDigitBinding(button) then
        local index,id=resolveSpellbook(name)
        if index>0 and id==tonumber(newId) and id~=observedId and PickupSpell and PlaceAction and ClearCursor then
            local _,oldRank=GetSpellInfo(observedId)
            local _,newRank=GetSpellInfo(id)
            local oldN=tonumber(string.match(oldRank or '', '%d+')) or 0
            local newN=tonumber(string.match(newRank or '', '%d+')) or 0
            if newN>oldN then
                PickupSpell(index,BOOKTYPE_SPELL or 'spell')
                if GetCursorInfo()=='spell' then PlaceAction(button) end
                ClearCursor()
            end
        end
    elseif op == 'put' and kind == 'empty' and slotHasDigitBinding(button) then
        local wanted = GetSpellInfo and GetSpellInfo(spellId)
        if not wanted or not managedMageSpells[wanted] then return end
        for i=1,10 do
            local k,id,n=visibleBarIdentity(i)
            if k=='spell' and n==wanted then return end
            if not k then
                -- An ambiguous unrelated button must not prevent placing a
                -- learned spell into a separately verified empty button.
                local rawKind,rawId=GetActionInfo(i)
                if rawKind=='spell' then
                    local dbName,bookName=auditActionIdentity(i,rawId)
                    if (not dbName or dbName=='') and (not bookName or bookName=='') then return end
                    if dbName==wanted or bookName==wanted then return end
                elseif not rawKind then return end
            end
        end
        local index, id = resolveSpellbook(wanted)
        if index>0 and id==spellId and PickupSpell and PlaceAction and ClearCursor then
            PickupSpell(index,BOOKTYPE_SPELL or 'spell')
            if GetCursorInfo()=='spell' then PlaceAction(button) end
            ClearCursor()
        end
    end
end

-- HD clients can expose a separate starting-area map (DeathknellStart)
-- whose yard dimensions differ from the standard Tirisfal map. Select
-- the actual parent map before reading *either* normalized position.
local tirisfalMapIndex = nil
local function selectGhostMap()
    SetMapToCurrentZone()
    if not GetMapInfo or GetMapInfo() ~= 'DeathknellStart' then return end
    if not SetMapZoom or not GetMapZones then return end
    -- WotLK Eastern Kingdoms is continent index 2. Verify the actual
    -- texture token rather than assuming the localized name or zone index.
    if tirisfalMapIndex then
        SetMapZoom(2, tirisfalMapIndex)
        if GetMapInfo() == 'Tirisfal' then return end
        tirisfalMapIndex = nil
    end
    local names = {GetMapZones(2)}
    for index = 1, #names do
        if names[index] == 'Tirisfal Glades' then
            SetMapZoom(2, index)
            if GetMapInfo() == 'Tirisfal' then
                tirisfalMapIndex = index
                return
            end
        end
    end
    -- Localized or custom zone names: discover the canonical texture once.
    for index = 1, #names do
        SetMapZoom(2, index)
        if GetMapInfo() == 'Tirisfal' then
            tirisfalMapIndex = index
            return
        end
    end
    SetMapToCurrentZone()
end

local recentKills = {}
local killSequence = 0
local lootSequence = 0
local killFrame = CreateFrame('Frame')
killFrame:RegisterEvent('COMBAT_LOG_EVENT_UNFILTERED')
killFrame:RegisterEvent('LOOT_OPENED')
killFrame:SetScript('OnEvent', function(_, event, ...)
    if event == 'LOOT_OPENED' then lootSequence = lootSequence + 1; return end
    -- Original 3.3.5a combat log arguments (no modern hideCaster/raidFlags).
    local timestamp, subevent, sourceGUID, sourceName, sourceFlags, destGUID, destName = ...
    if subevent == 'PARTY_KILL' and sourceGUID == UnitGUID('player') and
            type(destGUID) == 'string' and string.match(destGUID, '^0x[Ff]130%x%x%x%x%x%x%x%x%x%x%x%x$') then
        killSequence = killSequence + 1
        table.insert(recentKills, {seq=killSequence, guid=destGUID, name=destName or '', time=GetTime()})
        while #recentKills > 12 do table.remove(recentKills, 1) end
    end
end)

-- BEGIN TRAINER SERVICE AUDIT
local function trainerServiceRows()
    local total = GetNumTrainerServices() or 0
    local services = {}
    local available, unavailable, used, headers, collapsed, unknown = 0,0,0,0,0,0
    for i=1,math.min(total,10000) do
        local name, rank, category, expanded = GetTrainerServiceInfo(i)
        if category == 'available' and name then
            available = available + 1
            local cost = GetTrainerServiceCost and GetTrainerServiceCost(i)
            local required = GetTrainerServiceLevelReq and GetTrainerServiceLevelReq(i)
            if type(cost)=='number' and cost>=0 and type(required)=='number' and required>=0 then
                table.insert(services, table.concat({'Y', tostring(i), safe(name,55),
                    safe(rank,25), tostring(cost), tostring(required)}, '\t'))
            end
        elseif category == 'unavailable' then unavailable = unavailable + 1
        elseif category == 'used' then used = used + 1
        elseif category == 'header' then
            headers = headers + 1
            if not expanded or expanded==0 then collapsed = collapsed + 1 end
        else unknown = unknown + 1 end
    end
    local filter = GetTrainerServiceTypeFilter and GetTrainerServiceTypeFilter('available')
    local enabled = (filter==true or filter==1) and 1 or 0
    local complete = (total<=10000 and unknown==0 and available==#services and
                      collapsed==0 and enabled==1) and 1 or 0
    local audit = {total,available,unavailable,used,headers,collapsed,unknown,enabled,complete}
    return services, audit
end
-- END TRAINER SERVICE AUDIT

local function tickData()
    if GetTime() < completionRefreshUntil then queryCompletions() end
    local lines = {}
    local isTruncated = false
    local payloadBytes = 0
    -- Always reserve room for a terminal truncation marker.
    local function appendLine(line)
        if payloadBytes + string.len(line) + 1 > CAPACITY - 20 then
            isTruncated = true
            return false
        end
        table.insert(lines, line)
        payloadBytes = payloadBytes + string.len(line) + 1
        return true
    end
    local hp = UnitHealth('player') or 0
    local maxhp = UnitHealthMax('player') or 0
    -- Keep player and corpse markers on the same zone map. Do not change
    -- a world map the player is currently inspecting.
    local ghostMap = UnitIsGhost('player') and SetMapToCurrentZone and
        not (WorldMapFrame and WorldMapFrame:IsShown())
    if ghostMap then selectGhostMap() end
    local px, py = GetPlayerMapPosition('player')
    local guid = UnitGUID('player') or ''
    local zone = GetZoneText() or ''
    local combat = UnitAffectingCombat('player') and 1 or 0
    local dead = UnitIsDeadOrGhost('player') and 1 or 0
    local target = UnitExists('target') and (UnitGUID('target') or '') or ''
    local playerLine = table.concat({
        'P', safe(UnitName('player'), 50), safe(guid, 32),
        tostring(UnitLevel('player') or 0), tostring(hp), tostring(maxhp),
        tostring(combat), tostring(dead),
        string.format('%.5f', px or 0), string.format('%.5f', py or 0),
        tostring(GetCurrentMapContinent() or 0), tostring(GetCurrentMapZone() or 0),
        safe(zone, 55), safe(target, 32),
        safe(UnitName('target'), 50),
    }, '\t')
    appendLine(playerLine)
    if UnitXP and UnitXPMax then
        appendLine(table.concat({'PX', tostring(UnitXP('player') or 0),
            tostring(UnitXPMax('player') or 0)}, '\t'))
    end
    appendLine('LK\t' .. tostring(lootSequence))
    for i = #recentKills, 1, -1 do
        local k = recentKills[i]
        if GetTime()-k.time <= 90 then
            appendLine(table.concat({'KD',tostring(k.seq),safe(k.guid,32),safe(k.name,50)}, '\t'))
        end
    end
    -- Ghost is distinct from an unreleased corpse; only expose UI state.
    local ghost = UnitIsGhost('player') and 1 or 0
    local release = 0
    local retrieve = 0
    for i = 1, (STATICPOPUP_NUMDIALOGS or 4) do
        local popup = _G['StaticPopup' .. i]
        local button = _G['StaticPopup' .. i .. 'Button1']
        if popup and popup:IsShown() and button and button:IsEnabled() then
            if popup.which == 'DEATH' then release = 1 end
            if popup.which == 'RECOVER_CORPSE' then retrieve = 1 end
        end
    end
    local deathFields = {'DS', tostring(ghost), tostring(release), tostring(retrieve)}
    if ghostMap and GetCorpseMapPosition and GetMapInfo and
            (not GetCurrentMapDungeonLevel or (GetCurrentMapDungeonLevel() or 0) == 0) then
        local mapName = GetMapInfo()
        local cx, cy = GetCorpseMapPosition()
        local function validXY(x, y)
            return type(x) == 'number' and type(y) == 'number' and
                x >= 0 and x <= 1 and y >= 0 and y <= 1 and (x ~= 0 or y ~= 0)
        end
        if mapName and string.match(mapName, '^[A-Za-z0-9_]+$') and
                validXY(cx, cy) and validXY(px, py) then
            table.insert(deathFields, mapName)
            table.insert(deathFields, string.format('%.7f', cx))
            table.insert(deathFields, string.format('%.7f', cy))
        end
    end
    appendLine(table.concat(deathFields, '\t'))
    -- Optional, read-only WorldFrame hover: a name is only exported if the
    -- cursor is over the 3-D world, not a bag/chat/tooltip/action bar region.
    -- Python correlates this with a double-observed GO template/GUID and
    -- world distance before permitting any right-click.
    local hoveredWorldName, hoveredGuid, hoveredDead = '', '', '0'
    if GetMouseFocus and GetMouseFocus() == WorldFrame and
            GameTooltip and GameTooltip:IsShown() and
            GameTooltipTextLeft1 then
        hoveredWorldName = safe(GameTooltipTextLeft1:GetText(), 75)
        if UnitExists('mouseover') and UnitIsDead('mouseover') then
            hoveredGuid = UnitGUID('mouseover') or ''
            hoveredDead = hoveredGuid ~= '' and '1' or '0'
        end
    end
    local targeting = SpellIsTargeting and SpellIsTargeting() and '1' or '0'
    appendLine(table.concat({'G', hoveredWorldName, targeting, hoveredGuid, hoveredDead}, '\t'))
    -- Prioritize explicitly requested spellbook probes ahead of optional
    -- quest detail, gear, and merchant records so a busy frame cannot
    -- silently drop the result. SD always acknowledges the request.
    if observedAbilityName ~= '' and GetTime() < observedAbilityUntil then
        local bookIndex, spellId, status, matches =
            resolveSpellbook(observedAbilityName)
        appendLine(table.concat({'SD', safe(observedAbilityName,48),
            status, tostring(matches)}, '\t'))
        if bookIndex > 0 then
            appendLine(table.concat({'SF', tostring(bookIndex),
                tostring(spellId), safe(observedAbilityName,48)}, '\t'))
        end
    end
    -- BEGIN ACTIONBAR OBSERVATIONS
    -- Main bar observations are *priority* telemetry. Publishing these
    -- before quest/gear/merchant rows prevents omitted AS/ES data from
    -- causing repeated placement. AB never authorizes an input: its last
    -- field says whether the slot's digit key was independently verified.
    -- The 1-0 keys operate on the CURRENT visible main bar page.
    -- The same physical keys can select a different set of underlying
    -- action indexes after changing page; never trust base indices alone.
    local page = GetActionBarPage and GetActionBarPage() or 0
    if type(page) ~= 'number' or page < 1 or page > 6 or
            page ~= math.floor(page) then page = 0 end
    local freeAction = 0
    appendLine('AH\t' .. (GetActionInfo and '1' or '0'))
    if GetActionInfo then
        for slot = 1, 10 do
            local actionIndex = page > 1 and ((page-1)*12+slot) or slot
            local keyOK = page > 0 and slotHasDigitBinding(slot)
            local kind, rawId = GetActionInfo(actionIndex)
            if not kind then
                if keyOK and freeAction == 0 then
                    freeAction = slot
                end
            elseif kind == 'spell' then
                local id, name = resolveActionSpell(actionIndex, rawId)
                if id and name then
                    appendLine(table.concat({'AB', tostring(slot),
                        tostring(id), safe(name,44),
                        keyOK and '1' or '0'}, '\t'))
                    if keyOK then
                        local usable = IsUsableAction and IsUsableAction(slot) and 1 or 0
                        local inRange = IsActionInRange and IsActionInRange(slot)
                        local range = inRange == nil and -1 or (inRange == 1 and 1 or 0)
                        local cooldown = 0
                        if GetActionCooldown then
                            local start, duration, enabled = GetActionCooldown(slot)
                            if enabled == 1 and type(start) == 'number' and
                                    type(duration) == 'number' then
                                cooldown = math.max(0, math.min(300000,
                                    math.floor(1000*(start+duration-GetTime()))))
                            end
                        end
                        appendLine(table.concat({'AS', tostring(slot),
                            tostring(id), safe(name,44), tostring(usable),
                            tostring(range), tostring(cooldown)}, '\t'))
                    end
                end
            end
        end
    end
    if freeAction > 0 then
        appendLine('ES\t' .. tostring(freeAction))
    end
    -- BEGIN RAW ACTIONBAR AUDIT
    -- Read-only raw actionbar inspection. WoW 3.3.5a can page the
    -- visible primary bar (12 buttons per page). GetActionInfo(7) may be
    -- different from the visible button 7 when another page is selected.
    -- These rows must NEVER authorize PlaceAction or a guessed key press.
    appendLine('APG\t' .. tostring(page))
    if GetActionInfo then
        for button = 1, 10 do
            for view = 1, (page > 1 and 2 or 1) do
                local index = view == 1 and button or ((page-1)*12+button)
                local kind, id = GetActionInfo(index)
                if (not kind or kind=='empty') and (not HasAction or not HasAction(index)) then kind,id='empty',0 end
                local name = ''
                if kind == 'spell' and type(id) == 'number' then
                    local _, resolvedName = resolveActionSpell(index, id)
                    name = resolvedName or ''
                elseif kind == 'macro' and GetActionText then
                    name = GetActionText(index) or ''
                end
                -- Emit empty positions too: an unreported slot must be
                -- distinguishable from a genuinely empty position.
                local row = table.concat({'AR', view == 1 and 'base' or 'visible',
                    tostring(button), tostring(index), safe(kind or 'empty',24),
                    type(id) == 'number' and tostring(math.floor(id)) or '0',
                    safe(name,44), slotHasDigitBinding(button) and '1' or '0'}, '\t')
                appendLine(row)
            end
        end
    end
    -- END RAW ACTIONBAR AUDIT
    -- BEGIN ACTION IDENTITY TELEMETRY
    -- AX is purely diagnostic. Keep AS / legacy F unchanged until the
    -- user confirms which interpretation actually matches visible spells.
    if GetActionInfo then
        for button = 1, 10 do
            local index = page > 1 and (page-1)*12+button or button
            local kind, rawId = GetActionInfo(index)
            if kind == 'spell' and type(rawId) == 'number' and
                    rawId > 0 and rawId < 2147483648 then
                local dbName, bookName, bookId, dbIconOK, bookIconOK =
                    auditActionIdentity(index, rawId)
                appendLine(table.concat({'AX', tostring(button),
                    tostring(index), tostring(rawId),
                    safe(dbName,44), safe(bookName,44),
                    tostring(bookId), dbIconOK, bookIconOK}, '\t'))
            end
        end
    end
    -- END ACTION IDENTITY TELEMETRY
    -- END ACTIONBAR OBSERVATIONS
    if barEditEnabled and page==1 then
        for button=1,10 do
            local kind,id,name=visibleBarIdentity(button)
            if kind then
                appendLine(table.concat({'HV',tostring(button),kind,tostring(id),safe(name,44)}, '\t'))
            end
        end
    end
    -- Inventory tracking is read only. Match ItemId exactly against source
    -- Horde XML and report current inventory count in each fresh frame.
    if trackedQuestItemId > 0 and GetItemCount then
        local counted = GetItemCount(trackedQuestItemId, false)
        if type(counted) == 'number' and counted >= 0 and
                counted == math.floor(counted) and counted <= 200000 then
            -- GetItemInfo may initially return nil until the client caches
            -- the item. Keep reporting the ID and quantity, but never
            -- invent a journal item name when the lookup is unavailable.
            local itemName = GetItemInfo and GetItemInfo(trackedQuestItemId)
            appendLine(table.concat({'J', tostring(trackedQuestItemId),
                tostring(counted), safe(itemName, 65)}, '\t'))
        end
    end
    -- Optional status extension: no new protocol version is required. If the
    -- status line cannot fit, the existing truncation marker prevents guessing.
    local mana = UnitMana('player') or 0
    local maxmana = UnitManaMax('player') or 0
    local free, capacity = 0, 0
    for bag = 0, 4 do
        local slots = GetContainerNumSlots(bag) or 0
        capacity = capacity + slots
        for slot = 1, slots do
            local texture = GetContainerItemInfo(bag, slot)
            if not texture then free = free + 1 end
        end
    end
    -- Some WotLK builds may not expose durability on all equip slots.
    -- Report -1 when unavailable instead of assuming equipment is healthy.
    local durability = -1
    if GetInventoryItemDurability then
        for slot = 1, 19 do
            local now, maximum = GetInventoryItemDurability(slot)
            if now and maximum and maximum > 0 then
                local percent = math.floor(100 * now / maximum + 0.5)
                if durability < 0 or percent < durability then
                    durability = percent
                end
            end
        end
    end
    local talents = -1
    if UnitCharacterPoints then
        talents = UnitCharacterPoints('player') or -1
    end
    local _, classToken = UnitClass('player')
    local _, raceToken = UnitRace('player')
    appendLine(table.concat({'S', tostring(mana), tostring(maxmana),
        tostring(free), tostring(capacity), tostring(durability),
        tostring(talents), tostring(GetMoney() or 0),
        safe(classToken, 18), safe(raceToken, 18)}, '\t'))
    -- Combat observation. Creature entry is encoded in the 3.3.5a UnitGUID
    -- as 0xF130 + six hex digits for entry + six for spawn ID. Never infer it
    -- from localized NPC names or the currently selected target label.
    local targetGuid = UnitExists('target') and UnitGUID('target') or ''
    local targetEntry = 0
    if type(targetGuid) == 'string' and string.match(targetGuid, '^0x[Ff]130%x%x%x%x%x%x%x%x%x%x%x%x$') then
        targetEntry = tonumber(string.sub(targetGuid, 7, 12), 16) or 0
    end
    local targetHealth = UnitExists('target') and (UnitHealth('target') or 0) or 0
    local targetMax = UnitExists('target') and (UnitHealthMax('target') or 0) or 0
    local targetDead = UnitExists('target') and UnitIsDead('target') and 1 or 0
    local canAttack = UnitExists('target') and UnitCanAttack('player', 'target') and 1 or 0
    local targetRange = -1
    if UnitExists('target') and IsSpellInRange then
        local ok, value = pcall(IsSpellInRange, 'Fireball', 'target')
        if ok and value ~= nil then targetRange = value == 1 and 1 or 0 end
    end
    -- A hostile target is authorized for *defensive* combat only when
    -- target-of-target resolves to this exact player GUID, not merely because
    -- it is an attackable unit near the travel path.
    local attackingPlayer = '-1'
    if UnitExists('target') and UnitExists('targettarget') then
        attackingPlayer = UnitGUID('targettarget') == guid and '1' or '0'
    end
    -- Reaction 1..3 is an actively hostile (red) NPC faction; reaction 4
    -- is neutral (yellow) and must not be preemptively attacked.
    local reaction = UnitExists('target') and UnitReaction and
        UnitReaction('target', 'player') or nil
    if type(reaction) ~= 'number' or reaction < 1 or reaction > 8 then
        reaction = 0
    end
    appendLine(table.concat({'T', tostring(targetEntry), tostring(targetHealth),
        tostring(targetMax), tostring(targetDead), tostring(canAttack),
        tostring(targetRange), attackingPlayer, tostring(reaction),
        tostring(UnitExists('target') and UnitLevel('target') or 0),
        tostring(UnitExists('target') and UnitClassification('target') or ''),
        safe(UnitExists('target') and UnitCreatureType and UnitCreatureType('target') or '', 32)}, '\t'))
    local function known(spellId)
        if not IsSpellKnown then return -1 end
        local ok, value = pcall(IsSpellKnown, spellId)
        if not ok or value == nil then return -1 end
        return value and 1 or 0
    end
    local arcane = 0
    local armor = 0
    for i = 1, 40 do
        local name = UnitBuff('player', i)
        if not name then break end
        if name == 'Arcane Intellect' then arcane = 1 end
        if name == 'Frost Armor' or name == 'Ice Armor' or name == 'Mage Armor' then armor = 1 end
    end
    appendLine(table.concat({'B', tostring(known(1459)), tostring(arcane),
        tostring(known(168)), tostring(armor), tostring(known(133))}, '\t'))

    -- Read-only Mage sustenance telemetry: exact known conjured item IDs and
    -- verified bag/slot for the best available stack. The addon NEVER casts
    -- conjuration or uses food; the armed external controller decides.
    local conjuredFood = {5349, 1113, 1114, 1487, 8075, 8076, 22895, 22019}
    local conjuredWater = {5350, 2288, 2136, 3772, 8077, 8078, 8079, 30703, 22018}
    local function scanConjured(ids)
        local rankById = {}
        for rank, id in ipairs(ids) do rankById[id] = rank end
        local total, bestRank, bestBag, bestSlot, bestItem = 0, 0, -1, 0, 0
        for bag = 0, 4 do
            local slots = GetContainerNumSlots(bag) or 0
            for slot = 1, slots do
                local link = GetContainerItemLink(bag, slot)
                local id = link and tonumber(string.match(link, 'item:(%d+)'))
                local rank = id and rankById[id] or nil
                if rank then
                    local _, qty, locked = GetContainerItemInfo(bag, slot)
                    if type(qty) == 'number' and qty > 0 and not locked then
                        total = total + qty
                        if rank > bestRank then
                            bestRank, bestBag, bestSlot, bestItem = rank, bag, slot, id
                        end
                    end
                end
            end
        end
        return math.min(5000, total), bestBag, bestSlot, bestItem
    end
    local foodCount, foodBag, foodSlot, foodItem = scanConjured(conjuredFood)
    local waterCount, waterBag, waterSlot, waterItem = scanConjured(conjuredWater)
    -- Known instant healing potions only; observe, never use from Lua.
    local healingRanks = {[118]=1,[858]=2,[929]=3,[1710]=4,[3928]=5,
        [13446]=6,[22829]=7,[33447]=8}
    local potionBag,potionSlot,potionID,potionQty,potionRank = -1,0,0,0,0
    if GetContainerItemCooldown and GetContainerItemQuestInfo and GetItemInfo then
        for bag=0,4 do
            for slot=1,(GetContainerNumSlots(bag) or 0) do
                local link=GetContainerItemLink(bag,slot)
                local id=link and tonumber(string.match(link,'item:(%d+)'))
                local rank=id and healingRanks[id]
                if rank and rank>potionRank then
                    local _,qty,locked=GetContainerItemInfo(bag,slot)
                    local _,_,_,_,required=GetItemInfo(link)
                    local start,duration,enabled=GetContainerItemCooldown(bag,slot)
                    if qty and qty>0 and not locked and required and
                        required<=UnitLevel('player') and enabled==1 and
                        start and duration and (duration==0 or start+duration<=GetTime()) and
                        not GetContainerItemQuestInfo(bag,slot) then
                        potionBag,potionSlot,potionID,potionQty,potionRank=bag,slot,id,qty,rank
                    end
                end
            end
        end
    end
    -- First aid supplies: known bandage items (observe the best stack) and
    -- total linen cloth held. Crafting and use decisions live in Python.
    local clothIds = {[2589]=1,[2592]=2,[4306]=3,[4338]=4,[14047]=5,[21877]=6,[33470]=7}
    local clothTotals,bandageTotals = {0,0,0,0,0,0,0}, {0,0,0,0,0,0,0,0,0,0,0,0,0,0}
    local owner = UnitGUID('player')
    if owner ~= firstAidOwner then firstAidRank,firstAidOwner = -1,owner end
    local aidOpen = firstAidVisible() and 1 or 0
    if aidOpen==1 then
        local observed = firstAidRecipes()
        firstAidRank=observed
    end
    local learned = firstAidRank
    local skill,skillCap = 0,0
    if GetNumSkillLines and GetSkillLineInfo then
        for i=1,GetNumSkillLines() do
            local name,header,_,value,_,_,cap = GetSkillLineInfo(i)
            if not header and name=='First Aid' then
                skill,skillCap=tonumber(value) or 0,tonumber(cap) or 0
                break
            end
        end
    end
    local bandageBag,bandageSlot,bandageID,bandageQty,bandageRank = -1,0,0,0,0
    local clothCount = 0
    for bag=0,4 do
        for slot=1,(GetContainerNumSlots(bag) or 0) do
            local link=GetContainerItemLink(bag,slot)
            local id=link and tonumber(string.match(link,'item:(%d+)'))
            if id and clothIds[id] then
                local _,qty,locked=GetContainerItemInfo(bag,slot)
                if type(qty)=='number' and qty>0 and not locked then
                    clothTotals[clothIds[id]]=clothTotals[clothIds[id]]+qty
                    if id==2589 then clothCount=clothCount+qty end
                end
            end
            local rank=id and bandageRanks[id]
            if rank then
                local _,qty,locked=GetContainerItemInfo(bag,slot)
                if type(qty)=='number' and qty>0 and not locked then
                    bandageTotals[rank]=bandageTotals[rank]+qty
                    if rank>bandageRank or (rank==bandageRank and qty>bandageQty) then
                        bandageBag,bandageSlot,bandageID,bandageQty,bandageRank =
                            bag,slot,id,qty,rank
                    end
                end
            end
        end
    end
    clothCount = math.min(5000, clothCount)
    if bandageQty == 0 then bandageBag,bandageSlot,bandageID = -1,0,0 end
    appendLine(table.concat({'X', tostring(known(587)), tostring(known(5504)),
        tostring(foodCount), tostring(waterCount),
        tostring(foodBag), tostring(foodSlot), tostring(foodItem),
        tostring(waterBag), tostring(waterSlot), tostring(waterItem),
        tostring(potionBag), tostring(potionSlot), tostring(potionID), tostring(potionQty),
        tostring(bandageBag), tostring(bandageSlot), tostring(bandageID),
        tostring(bandageQty), tostring(clothCount), tostring(learned),
        tostring(skill), tostring(skillCap), table.concat(clothTotals,'\t'),
        table.concat(bandageTotals,'\t'), tostring(aidOpen)}, '\t'))
    -- BEGIN HEARTHSTONE TELEMETRY
    do
    -- Bind map and remaining stone cooldown, from the server's own state.
    -- Hearthstone is not an equippable bag; observe its exact slot separately.
    -- The ride is verified through position telemetry, never through this row.
    local hearthMap,hearthCd,bindName = -1,-1,''
    if GetBindLocation then
        -- WotLK 3.3.5's native hearth API: GetBindLocation() returns the
        -- bound subzone name (e.g. 'Brill'). GetHearthstoneInfo is a 4.x+
        -- API and GetHomeContinent/GetHomeZone are Vanilla/TBC-era: this
        -- client has neither, so both guards below were always false and
        -- the bot could not observe a bind that had actually succeeded
        -- (runs 20261129-074831 and 20261129-162321). Python resolves the
        -- map from this town name; the row stays tab-separated.
        local ok,name = pcall(GetBindLocation)
        if ok and type(name) == 'string' and name ~= '' and name ~= HOME_INN then
            bindName = name
        end
    elseif GetHearthstoneInfo then
        -- Unbound returns nil or a 0,0 point; a real bind never sits at 0,0.
        -- Map id 0 (Eastern Kingdoms) is valid, so the point decides bound.
        local ok,m,x,y = pcall(GetHearthstoneInfo)
        if ok and m and x and y and x > 0 and y > 0 and m >= 0 then
            hearthMap = m
        end
    elseif GetHomeContinent and GetHomeZone then
        -- 3.3.5 clients have no GetHearthstoneInfo (retail-era API; run
        -- 20261129-074831 proved the guard above never fired on this
        -- client). The home bind is GetHomeContinent()+GetHomeZone(),
        -- removed in 4.x: zone 0/nil means unbound, continent is the map.
        local okC,c = pcall(GetHomeContinent)
        local okZ,z = pcall(GetHomeZone)
        if okC and c and c >= 0 and okZ and z and z > 0 then
            hearthMap = c
        end
    end
    if GetItemCooldown then
        local start,duration = GetItemCooldown(6948)
        if start and duration and duration>0 and start+duration>GetTime() then
            hearthCd=math.ceil(start+duration-GetTime())
        else
            hearthCd=0
        end
    end
    local stoneBag,stoneSlot = -1,0
    if GetContainerItemLink then
        for bag=0,4 do
            for slot=1,(GetContainerNumSlots(bag) or 0) do
                local link=GetContainerItemLink(bag,slot)
                if link and tonumber(string.match(link,'item:(%d+)'))==6948 then
                    local _,_,locked=GetContainerItemInfo(bag,slot)
                    if not locked then stoneBag,stoneSlot=bag,slot end
                end
            end
        end
    end
    appendLine(table.concat({'HS', tostring(hearthMap),
        tostring(hearthCd), safe(bindName, 64),stoneBag,stoneSlot}, '\t'))
    end
    -- END HEARTHSTONE TELEMETRY
    -- Fast, observable Fireball input. Never guess an action-bar slot:
    -- export a digit key ONLY when its bound button actually holds the
    -- Fireball spell (not a macro or unrelated action). Cast timing is
    -- measured from UnitCastingInfo, not projectile impact guesses.
    local fireballKey = '-'
    local fireballName = GetSpellInfo and GetSpellInfo(133)
    if fireballName and GetActionInfo and page > 0 then
        for button = 1, 10 do
            local actionIndex = page > 1 and ((page-1)*12+button) or button
            local kind, rawId = GetActionInfo(actionIndex)
            if kind == 'spell' and slotHasDigitBinding(button) then
                local spellId, name = resolveActionSpell(actionIndex, rawId)
                if spellId and spellId > 0 and name == fireballName then
                    fireballKey = button == 10 and '0' or tostring(button)
                    break
                end
            end
        end
    end
    local remaining = -1
    if UnitCastingInfo then
        local castName, _, _, _, startTime, endTime =
            UnitCastingInfo('player')
        if castName == fireballName and type(endTime) == 'number' then
            remaining = math.max(0, math.min(20000,
                math.floor(endTime - GetTime() * 1000)))
        end
    end
    appendLine(table.concat({'F', fireballKey, tostring(remaining)}, '\t'))
    local lootCount = 0
    if LootFrame and LootFrame:IsShown() and GetNumLootItems then
        lootCount = math.min(GetNumLootItems() or 0, 16)
    end
    appendLine(table.concat({'L', tostring(lootCount),
        (LootFrame and LootFrame:IsShown()) and '1' or '0'}, '\t'))
    -- Read-only NPC dialogue state. GetQuestID() reads the open quest frame,
    -- not the quest log; 0 means the client did not expose a quest ID.
    local dialog = 'none'
    if QuestFrame and QuestFrame:IsShown() then
        if QuestFrameDetailPanel and QuestFrameDetailPanel:IsShown() then
            dialog = 'detail'
        elseif QuestFrameProgressPanel and QuestFrameProgressPanel:IsShown() then
            dialog = 'progress'
        elseif QuestFrameRewardPanel and QuestFrameRewardPanel:IsShown() then
            dialog = 'reward'
        elseif QuestFrameGreetingPanel and QuestFrameGreetingPanel:IsShown() then
            dialog = 'greeting'
        end
    elseif GossipFrame and GossipFrame:IsShown() then
        dialog = 'gossip'
    end
    local dialogQuestID = 0
    if (dialog == 'detail' or dialog == 'progress' or dialog == 'reward') and GetQuestID then
        dialogQuestID = tonumber(GetQuestID()) or 0
    end
    -- On some WotLK 3.3.5 clients GetQuestID() returns 0 while the quest
    -- detail frame is visible. GetTitleText() is supplied by the original
    -- QuestFrame UI and identifies the displayed quest by its visible title.
    -- Only include the title when a quest panel is actually visible; never
    -- reuse stale text outside a quest frame.
    local dialogQuestTitle = ''
    if (dialog == 'detail' or dialog == 'progress' or dialog == 'reward') and GetTitleText then
        dialogQuestTitle = safe(GetTitleText(), 100)
    end
    -- Use the *currently shown* quest panel's text only if the client API
    -- does not supply a title. Do not reuse stale text from an invisible panel.
    if dialogQuestTitle == '' and dialog == 'progress' and QuestProgressTitleText
            and QuestProgressTitleText:IsShown() then
        dialogQuestTitle = safe(QuestProgressTitleText:GetText(), 100)
    elseif dialogQuestTitle == '' and (dialog == 'detail' or dialog == 'reward')
            and QuestInfoTitleHeader and QuestInfoTitleHeader:IsShown() then
        dialogQuestTitle = safe(QuestInfoTitleHeader:GetText(), 100)
    end
    local rewardChoices, moneyRequired = -1, -1
    if dialog == 'reward' then
        if GetNumQuestChoices then rewardChoices = GetNumQuestChoices() or -1 end
        if GetQuestMoneyToGet then moneyRequired = GetQuestMoneyToGet() or 0 end
    end
    appendLine(table.concat({'I', dialog, tostring(dialogQuestID), dialogQuestTitle,
        tostring(rewardChoices), tostring(moneyRequired)}, '\t'))
    -- Gossip service options are distinct from available/active quest titles.
    -- 3.3.5a GetGossipOptions returns alternating (text, type) values.
    -- Export a COMPLETE numbered list only if it fits; Python must not
    -- guess that the first option is always training or merchant service.
    if dialog == 'gossip' and GetNumGossipOptions and GetGossipOptions then
        local count = GetNumGossipOptions() or 0
        if count >= 0 and count <= 32 then
            local pairValues = {GetGossipOptions()}
            local rows = {}
            local valid = true
            for i = 1, count do
                local name = pairValues[2*i - 1]
                local kind = pairValues[2*i]
                if type(name) ~= 'string' or name == '' or
                        type(kind) ~= 'string' or kind == '' then
                    valid = false
                    break
                end
                table.insert(rows, table.concat({'H', tostring(i),
                    safe(kind, 24), safe(name, 90)}, '\t'))
            end
            local needed = 7
            for _, row in ipairs(rows) do
                needed = needed + string.len(row) + 1
            end
            if valid and payloadBytes + needed <= CAPACITY - 20 then
                appendLine(table.concat({'K', tostring(count)}, '\t'))
                for _, row in ipairs(rows) do appendLine(row) end
            end
        end
    end
    -- Read actual reward options from the visible quest panel, rather than
    -- assuming quest IDs have the same items/order on every server. GetItemInfo
    -- may be uncached: report an unknown slot/level and let Python fail closed.
    if dialog == 'reward' and rewardChoices and rewardChoices > 0 and
            rewardChoices <= 12 and GetQuestItemInfo then
        for i = 1, rewardChoices do
            local ok, name, texture, quantity, quality, usable = pcall(GetQuestItemInfo, 'choice', i)
            if not ok then name, usable, quantity = nil, nil, nil end
            local link = GetQuestItemLink and GetQuestItemLink('choice', i) or nil
            local itemId = link and tonumber(string.match(link, 'item:(%d+)')) or 0
            local itemLevel, equipSlot, vendorPrice = -1, '', -1
            if link and GetItemInfo then
                local cached, _, _, _, level, _, _, _, _, slot, _, price =
                    pcall(GetItemInfo, link)
                if cached then
                    itemLevel = tonumber(level) or -1
                    equipSlot = safe(slot, 32)
                    vendorPrice = tonumber(price) or -1
                end
            end
            local usableFlag = usable == nil and '-1' or (usable and '1' or '0')
            if not appendLine(table.concat({'R', tostring(i), safe(name, 80),
                usableFlag, equipSlot, tostring(itemLevel), tostring(itemId),
                tostring(vendorPrice), tostring(math.max(1, tonumber(quantity) or 1))}, '\t')) then
                break
            end
        end
    end
    -- Find the exact on-screen button associated with each *active* quest.
    -- GossipTitleButtonN's frame N is NOT the same as its GetID(): available
    -- quests appear first, so a quest with active index 1 may be button 3.
    -- The frame is the one a human actually clicks. 0 = no unique visible match.
    local function activeButton(source, questIndex)
        local number = 0
        for i = 1, 32 do
            local button = _G[(source == 'gossip' and 'GossipTitleButton' or 'QuestTitleButton') .. i]
            if button and button:IsShown() and button:GetID() == questIndex and
                    ((source == 'gossip' and button.type == 'Active') or
                     (source == 'greeting' and button.isActive == 1)) then
                if number ~= 0 then return 0 end
                number = i
            end
        end
        return number
    end
    -- Active quest-list entries are different from the quest progress/reward
    -- panel. The 3.3.5a GossipFrame API returns four fields per active quest:
    -- title, level, isLowLevel, isComplete. QuestFrameGreetingPanel uses
    -- GetActiveTitle(i) -> title, isComplete. Report only active quest entries;
    -- never choose a quest from the available/new quest list by accident.
    if dialog == 'gossip' and GetNumGossipActiveQuests and GetGossipActiveQuests then
        local count = math.min(GetNumGossipActiveQuests() or 0, 32)
        local options = {GetGossipActiveQuests()}
        for i = 1, count do
            local title = options[(i - 1) * 4 + 1]
            local isComplete = options[(i - 1) * 4 + 4]
            if title then
                appendLine(table.concat({'A', 'gossip', tostring(i),
                    isComplete and '1' or '0', safe(title, 100),
                    tostring(activeButton('gossip', i))}, '\t'))
            end
        end
    elseif dialog == 'greeting' and GetNumActiveQuests and GetActiveTitle then
        local count = math.min(GetNumActiveQuests() or 0, 32)
        for i = 1, count do
            local title, isComplete = GetActiveTitle(i)
            if title then
                appendLine(table.concat({'A', 'greeting', tostring(i),
                    isComplete and '1' or '0', safe(title, 100),
                    tostring(activeButton('greeting', i))}, '\t'))
            end
        end
    end
    -- Available quests are separate from active turn-ins, and may share
    -- the same NPC. The actual on-screen button ID avoids indexing errors.
    local function availableButton(source, questIndex)
        local number = 0
        for n = 1, 32 do
            local button = _G[(source == 'gossip' and 'GossipTitleButton' or 'QuestTitleButton') .. n]
            if button and button:IsShown() and button:GetID() == questIndex and
                    ((source == 'gossip' and button.type == 'Available') or
                     (source == 'greeting' and button.isActive == 0)) then
                if number ~= 0 then return 0 end
                number = n
            end
        end
        return number
    end
    if dialog == 'gossip' and GetNumGossipAvailableQuests and GetGossipAvailableQuests then
        local count = math.min(GetNumGossipAvailableQuests() or 0, 32)
        local options = {GetGossipAvailableQuests()}
        for i = 1, count do
            local title = options[(i - 1) * 5 + 1]
            if title then
                appendLine(table.concat({'V', 'gossip', tostring(i), safe(title, 100),
                    tostring(availableButton('gossip', i))}, '\t'))
            end
        end
    elseif dialog == 'greeting' and GetNumAvailableQuests and GetAvailableTitle then
        local count = math.min(GetNumAvailableQuests() or 0, 32)
        for i = 1, count do
            local title = GetAvailableTitle(i)
            if title then
                appendLine(table.concat({'V', 'greeting', tostring(i), safe(title, 100),
                    tostring(availableButton('greeting', i))}, '\t'))
            end
        end
    end
    -- Publish the complete current journal before historical completion flags.
    local entries = GetNumQuestLogEntries() or 0
    for i = 1, entries do
        local title, level, _, _, isHeader, _, isComplete, _, questID = GetQuestLogTitle(i)
        if not isHeader and questID and questID > 0 then
            recentlyObservedQuestIds[questID] = true
            local qid = tostring(questID)
            local complete = (isComplete == 1) and '1' or '0'
            if not appendLine(table.concat({'Q', qid, tostring(level or 0), complete,
                safe(title, 70)}, '\t')) then break end
            local objectiveCount = GetNumQuestLeaderBoards(i) or 0
            for j = 1, objectiveCount do
                local description, kind, finished = GetQuestLogLeaderBoard(j, i)
                if not appendLine(table.concat({'O', qid, tostring(j),
                    finished and '1' or '0', safe(kind, 20), safe(description, 90)}, '\t')) then
                    break
                end
            end
        end
    end
    -- Distinguish an empty list from an incomplete/filtered trainer scan.
    -- N = class trainer frame; N2 = generic (profession) trainer frame.
    local trainerFrameKind = 0
    if ClassTrainerFrame and ClassTrainerFrame:IsShown() then trainerFrameKind = 1
    elseif TrainerFrame and TrainerFrame:IsShown() then trainerFrameKind = 2 end
    if trainerFrameKind > 0 and
            GetNumTrainerServices and GetTrainerServiceInfo then
        local services,audit = trainerServiceRows()
        local function header(count)
            return table.concat({trainerFrameKind==2 and 'N2' or 'N','1',
                tostring(count),unpack(audit)}, '\t')
        end
        local needed = string.len(header(#services))+1
        for _, row in ipairs(services) do needed = needed+string.len(row)+1 end
        if #services<=120 and payloadBytes+needed <= CAPACITY-20 then
            appendLine(header(#services))
            for _, row in ipairs(services) do appendLine(row) end
        else
            -- Keep window visibility and counts even when the rows don't fit.
            audit[9]=0
            appendLine(header(0))
        end
    end
    -- Completed quest history is intentionally profile-agnostic: emit observed
    -- server flags and recent journal IDs, not hard-coded quest 363.
    local completionStates = {}
    if completionCache then
        for id, done in pairs(completionCache) do
            if type(id) == 'number' and id > 0 and (done == true or done == 1) then
                completionStates[id] = 1
            end
        end
    end
    if IsQuestFlaggedCompleted then
        for id in pairs(recentlyObservedQuestIds) do
            local ok, done = pcall(IsQuestFlaggedCompleted, id)
            if ok and done ~= nil then
                if done == true or done == 1 then completionStates[id] = 1
                elseif completionStates[id] ~= 1 then completionStates[id] = 0 end
            end
        end
    end
    local completedIds = {}
    for id in pairs(completionStates) do table.insert(completedIds, id) end
    table.sort(completedIds)
    -- Bound the historical flag block. At early levels all history fits; on
    -- longer characters we prioritize recently seen quests first.
    local emitted = {}
    local recentIds = {}
    for id in pairs(recentlyObservedQuestIds) do table.insert(recentIds,id) end
    table.sort(recentIds)
    local count = 0
    for _, id in ipairs(recentIds) do
        if completionStates[id] ~= nil and count < 100 then
            appendLine(table.concat({'C', tostring(id), tostring(completionStates[id])}, '\t'))
            emitted[id] = true
            count = count + 1
        end
    end
    for _, id in ipairs(completedIds) do
        if not emitted[id] and count < 100 then
            local row = table.concat({'C', tostring(id), tostring(completionStates[id])}, '\t')
            if payloadBytes + string.len(row) + 1 > CAPACITY - 20 then break end
            appendLine(row)
            count = count + 1
        end
    end
    -- Optional bounded inventory scan for Mage cloth and main-hand upgrades. No equipment
    -- changes are made by this addon. Do not truncate core quest telemetry when
    -- the inventory has too many records: Z=0 disables automatic gear actions.
    local armorSlots = {
        INVTYPE_HEAD=1, INVTYPE_SHOULDER=3, INVTYPE_CHEST=5,
        INVTYPE_ROBE=5, INVTYPE_WAIST=6, INVTYPE_LEGS=7,
        INVTYPE_FEET=8, INVTYPE_WRIST=9, INVTYPE_HAND=10,
        INVTYPE_CLOAK=15
    }
    local mainLink = GetInventoryItemLink and GetInventoryItemLink('player',16)
    local offLink = GetInventoryItemLink and GetInventoryItemLink('player',17)
    local mainSubtype = nil
    if mainLink then
        local _,_,_,_,_,_,sub = GetItemInfo(mainLink)
        mainSubtype = sub
    end
    local weaponSkills = {Staves='Staves', Daggers='Daggers', Swords='Swords', ['One-Handed Swords']='Swords'}
    local function hasWeaponSkill(subtype)
        if mainSubtype == subtype then return true end
        local wanted = weaponSkills[subtype]
        if not wanted then return false end
        if GetNumSkillLines and GetSkillLineInfo then
            for i=1,GetNumSkillLines() do
                local name,header,_,rank = GetSkillLineInfo(i)
                if not header and name==wanted and (tonumber(rank) or 0)>0 then return true end
            end
        end
        local index = resolveSpellbook(wanted)
        return index and index>0
    end
    local function armorInfo(link)
        if not link or not GetItemInfo then return nil, false end
        local name, _, _, level, req, category, subtype, _, equip =
            GetItemInfo(link)
        if not name then return nil, true end
        local weapon = category=='Weapon' and weaponSkills[subtype] and
            (equip=='INVTYPE_WEAPON' or equip=='INVTYPE_WEAPONMAINHAND' or equip=='INVTYPE_2HWEAPON')
        if not weapon and (category ~= 'Armor' or subtype ~= 'Cloth' or not armorSlots[equip]) then
            return nil, false
        end
        local id = tonumber(string.match(link, 'item:(%d+)')) or 0
        if id < 1 then return nil, true end
        local stats = GetItemStats and GetItemStats(link) or {}
        if type(stats) ~= 'table' then stats = {} end
        -- Weight Mage primary attributes. Item level is only a tie-breaker.
        local score = math.floor(
            20*(stats.ITEM_MOD_SPELL_POWER_SHORT or 0) +
            10*(stats.ITEM_MOD_INTELLECT_SHORT or 0) +
            5*(stats.ITEM_MOD_SPIRIT_SHORT or 0) +
            3*(stats.ITEM_MOD_STAMINA_SHORT or 0) +
            6*(stats.ITEM_MOD_SPELL_HASTE_RATING_SHORT or 0) +
            6*(stats.ITEM_MOD_SPELL_CRIT_RATING_SHORT or 0) + 0.5)
        -- Human-readable caster stat list for the Python side to narrate
        -- the worn-vs-found comparison; only non-zero scored stats.
        local shown = {}
        local function pushStat(token, value)
            value = tonumber(value) or 0
            if value ~= 0 then table.insert(shown, token .. tostring(value)) end
        end
        pushStat('SPD', stats.ITEM_MOD_SPELL_POWER_SHORT)
        pushStat('INT', stats.ITEM_MOD_INTELLECT_SHORT)
        pushStat('SPI', stats.ITEM_MOD_SPIRIT_SHORT)
        pushStat('STA', stats.ITEM_MOD_STAMINA_SHORT)
        pushStat('HST', stats.ITEM_MOD_SPELL_HASTE_RATING_SHORT)
        pushStat('CRT', stats.ITEM_MOD_SPELL_CRIT_RATING_SHORT)
        local canEquip = IsEquippableItem and IsEquippableItem(link) and 1 or 0
        if weapon and (not hasWeaponSkill(subtype) or offLink) then canEquip=0 end
        return {id=id, name=safe(name, 55), ilvl=tonumber(level) or -1,
                req=tonumber(req) or -1, inv=weapon and 16 or armorSlots[equip],
                score=score, allowed=canEquip,
                statstr=safe(table.concat(shown, ','), 96)}, false
    end
    local rows = {}
    local gearComplete = 1
    for slot = 1, 19 do
        local link = GetInventoryItemLink and GetInventoryItemLink('player', slot)
        if link then
            local gear, unknown = armorInfo(link)
            if unknown then gearComplete = 0 end
            if gear and gear.inv == slot then
                table.insert(rows, table.concat({'W', tostring(slot),
                    tostring(gear.id), tostring(gear.ilvl),
                    tostring(gear.score), gear.name, gear.statstr}, '\t'))
            end
        end
    end
    local found = 0
    for bag = 0, 4 do
        for slot = 1, GetContainerNumSlots(bag) or 0 do
            local link = GetContainerItemLink(bag, slot)
            if link then
                local item, unknown = armorInfo(link)
                if unknown then gearComplete = 0 end
                if item then
                    found = found + 1
                    if found <= 20 then
                        table.insert(rows, table.concat({'U', tostring(bag),
                            tostring(slot), tostring(item.id), tostring(item.inv),
                            tostring(item.ilvl), tostring(item.req),
                            tostring(item.score), tostring(item.allowed),
                            item.name, item.statstr}, '\t'))
                    else
                        gearComplete = 0
                    end
                end
            end
        end
    end
    local mainGear = mainLink and armorInfo(mainLink) or nil
    local weaponSafe = not offLink and (not mainLink or (mainGear and mainGear.inv==16))
    -- Report only an unambiguous enabled equipment-binding confirmation.
    -- -1 means a visible dialog that cannot be safely attributed to equip.
    local bindPopup = 0
    for i = 1, (STATICPOPUP_NUMDIALOGS or 4) do
        local popup = _G['StaticPopup' .. i]
        local button = _G['StaticPopup' .. i .. 'Button1']
        if popup and popup:IsShown() then
            if bindPopup == 0 and i <= 4 and button and button:IsEnabled() and
                    (popup.which == 'EQUIP_BIND' or popup.which == 'AUTOEQUIP_BIND') then
                bindPopup = i
            else
                bindPopup = -1
            end
        end
    end
    local bytes = 16
    for _, row in ipairs(rows) do bytes = bytes + string.len(row) + 1 end
    if gearComplete == 1 and payloadBytes + bytes <= CAPACITY - 20 then
        for _, row in ipairs(rows) do appendLine(row) end
        appendLine('Z\t1')
        appendLine('WG\t' .. (weaponSafe and '1' or '0') .. '\t' .. tostring(bindPopup))
    elseif payloadBytes + 4 <= CAPACITY - 20 then
        appendLine('Z\t0')
    end
    -- Compact, optional bag capacity snapshot. Never guess bag size from
    -- GetItemInfo's stack limit, and never treat specialty bags as upgrades.
    if not (MerchantFrame and MerchantFrame:IsShown()) and
            GetItemFamily and GetCursorInfo and not GetCursorInfo() and
            GetContainerItemLink and GetInventoryItemLink and GetItemInfo then
        local bagRows,candidates={},{}
        local complete=true
        for bag=1,4 do
            local link=GetInventoryItemLink('player',19+bag)
            local id=link and tonumber(string.match(link,'item:(%d+)')) or 0
            local size=GetContainerNumSlots(bag) or 0
            local family=0
            if link then family=GetItemFamily(link) end
            if (id==0)~=(size==0) or family==nil then complete=false end
            table.insert(bagRows,table.concat({'BE',bag,id,size,family or 0},'\t'))
        end
        for bag=0,4 do
            for slot=1,(GetContainerNumSlots(bag) or 0) do
                local link=GetContainerItemLink(bag,slot)
                if link then
                    local name,_,_,_,required,_,_,_,equipLoc=GetItemInfo(link)
                    local _,_,locked=GetContainerItemInfo(bag,slot)
                    if not name or not equipLoc then
                        complete=false
                    elseif equipLoc=='INVTYPE_BAG' and GetItemFamily(link)==0 and
                            not locked and (required or 0)<=UnitLevel('player') then
                        local id=tonumber(string.match(link,'item:(%d+)'))
                        local size=observedBagSize(link)
                        if id and size then
                            table.insert(candidates,table.concat({'BC',bag,slot,id,size},'\t'))
                        else
                            complete=false
                        end
                    end
                end
            end
        end
        local needed=12
        for _,row in ipairs(bagRows) do needed=needed+string.len(row)+1 end
        for _,row in ipairs(candidates) do needed=needed+string.len(row)+1 end
        if complete and #candidates<=64 and payloadBytes+needed<=CAPACITY-20 then
            appendLine('BG\t'..#candidates)
            for _,row in ipairs(bagRows) do appendLine(row) end
            for _,row in ipairs(candidates) do appendLine(row) end
        end
    end
    -- Merchant sales candidates are read only. Never emit bags, active quest
    -- items, soulbound equipment on the character, or item classes unknown to
    -- this 3.3.5 client. Never call UseContainerItem inside the addon.
    -- The Python controller verifies full frames twice, then right-clicks
    -- only one selected, verified slot and checks sale results.
    -- Quest starters may not have the active quest-item flag.
    if GetContainerItemQuestInfo and GetContainerItemLink then
        for bag=0,4 do
            for slot=1,(GetContainerNumSlots(bag) or 0) do
                local link=GetContainerItemLink(bag,slot)
                local id=link and tonumber(string.match(link,'item:(%d+)'))
                if id then
                    local _,questID,active=GetContainerItemQuestInfo(bag,slot)
                    if tonumber(questID) and tonumber(questID)>0 then
                        local _,_,locked=GetContainerItemInfo(bag,slot)
                        local row=table.concat({'IQ',bag,slot,id,questID,
                            active and 1 or 0,locked and 1 or 0},'\t')
                        if payloadBytes+string.len(row)+1<=CAPACITY-20 then
                            appendLine(row)
                        end
                    end
                end
            end
        end
    end
    -- BEGIN MERCHANT CANDIDATE BATCH
    do
        local merchantVisible = MerchantFrame and MerchantFrame:IsShown()
        local rows = {}
        -- The buyback tab can ignore right-click sales; require the normal
        -- merchant sell tab and a quest-item API before authorizing sales.
        local saleScanComplete = (
            GetContainerItemQuestInfo and
            (not merchantVisible or not MerchantFrame.selectedTab or MerchantFrame.selectedTab == 1)
            ) and 1 or 0
        local equipTypes = {
            INVTYPE_HEAD=1, INVTYPE_NECK=1, INVTYPE_SHOULDER=1,
            INVTYPE_BODY=1, INVTYPE_CHEST=1, INVTYPE_ROBE=1,
            INVTYPE_WAIST=1, INVTYPE_LEGS=1, INVTYPE_FEET=1,
            INVTYPE_WRIST=1, INVTYPE_HAND=1, INVTYPE_FINGER=1,
            INVTYPE_TRINKET=1, INVTYPE_CLOAK=1,
            INVTYPE_WEAPON=1, INVTYPE_2HWEAPON=1,
            INVTYPE_WEAPONMAINHAND=1, INVTYPE_WEAPONOFFHAND=1,
            INVTYPE_SHIELD=1, INVTYPE_HOLDABLE=1, INVTYPE_RANGED=1,
            INVTYPE_RANGEDRIGHT=1, INVTYPE_THROWN=1, INVTYPE_RELIC=1
        }
        if saleScanComplete == 1 then
            for bag = 0, 4 do
                for slot = 1, (GetContainerNumSlots(bag) or 0) do
                    local link = GetContainerItemLink(bag, slot)
                    if link then
                        local _, qty, locked = GetContainerItemInfo(bag, slot)
                        local id = tonumber(string.match(link, 'item:(%d+)'))
                        local name, _, quality, _, _, itemType, subtype,
                            _, equipLoc, _, price = GetItemInfo(link)
                        local isQuest, startsQuest = GetContainerItemQuestInfo(bag, slot)
                        -- Uncached item metadata must not authorize a sale.
                        if not (id and qty and quality and price and itemType
                                and equipLoc and name) then
                            -- During a live sale, omit only this unresolved slot.
                            -- Outside the merchant, require a full inventory scan
                            -- for resale estimates and training decisions.
                            if not merchantVisible then saleScanComplete = 0 end
                        elseif (not isQuest and not (tonumber(startsQuest) and tonumber(startsQuest)>0) and itemType ~= ITEM_CLASS_QUEST and itemType~='Quest'
                                and itemType~='Container' and itemType~='Key' and id~=6948
                                -- Ordinary white food/drink may be sold too.
                                -- Python independently protects healing/mana potions.
                                and (itemType~='Consumable' or bandageRanks[id] or id==3434 or
                                     (quality==1 and subtype and subtype~='Bandage'))
                                and not locked and price > 0 and
                                -- Preserve Mage-compatible equipment we do not score yet.
                                not (equipLoc=='INVTYPE_HOLDABLE' or equipLoc=='INVTYPE_FINGER' or
                                     equipLoc=='INVTYPE_NECK' or equipLoc=='INVTYPE_TRINKET' or
                                     (itemType=='Weapon' and (subtype=='Wands' or
                                       (weaponSkills[subtype] and equipLoc=='INVTYPE_WEAPONOFFHAND')))) and
                                (quality == 0 or
                                 (quality <= 2 and equipTypes[equipLoc]) or
                                 (quality == 2 and itemType=='Recipe' and equipLoc=='') or
                                 (quality == 1 and equipLoc==''))) then
                            table.insert(rows, table.concat({
                                'D', tostring(bag), tostring(slot),
                                tostring(id), tostring(qty), tostring(quality),
                                tostring(price), '0', tostring(locked and 1 or 0),
                                safe((quality==2 and itemType=='Recipe' and equipLoc=='') and 'VENDOR_RECIPE' or
                                     ((quality==1 and equipLoc=='') and 'VENDOR_JUNK' or equipLoc), 27)}, '\t'))
                        end
                    end
                end
            end
        end
        -- A live merchant frame can publish a deterministic bounded batch.
        -- Every emitted row has complete metadata and has passed the original
        -- exclusions; omitted rows confer no permission to sell. M=1 means
        -- the announced candidate batch is complete, not that all bags are
        -- resolved. Off-merchant cash estimates still require the full scan.
        local batch = {}
        local needed = 12
        for _, row in ipairs(rows) do
            local cost = string.len(row) + 1
            if #batch >= 64 or payloadBytes + needed + cost > CAPACITY - 20 then
                if not merchantVisible or #batch == 0 then saleScanComplete = 0 end
                break
            end
            table.insert(batch, row)
            needed = needed + cost
        end
        if payloadBytes + needed > CAPACITY - 20 then saleScanComplete = 0 end
        rows = batch
        if saleScanComplete == 1 then
            appendLine(table.concat({'M','1',tostring(#rows),merchantVisible and '1' or '0'}, '\t'))
            for _, row in ipairs(rows) do appendLine(row) end
        else
            if payloadBytes + 10 <= CAPACITY - 20 then
                appendLine('M\t0\t0\t' .. (merchantVisible and '1' or '0'))
            end
        end
    end
    -- END MERCHANT CANDIDATE BATCH
    -- Optional talent/cast/aura records follow the priority quest data.
    -- One controller-requested talent, resolved by *name* to the real
    -- tree/index on this 3.3.5a client. The addon NEVER spends points.
    if observedTalentName ~= '' and GetNumTalentTabs and
            GetNumTalents and GetTalentInfo then
        local found = false
        for tree = 1, GetNumTalentTabs() do
            for index = 1, GetNumTalents(tree) do
                local name, _, _, _, rank, maximum, _, learnable =
                    GetTalentInfo(tree,index)
                if name == observedTalentName and type(rank) == 'number' and
                        type(maximum) == 'number' and maximum > 0 then
                    local can = learnable == nil and -1 or (learnable and 1 or 0)
                    local row = table.concat({'TL',tostring(tree),
                        tostring(index),tostring(rank),tostring(maximum),
                        tostring(can),safe(name,48)}, '\t')
                    if payloadBytes + string.len(row) + 1 <= CAPACITY - 20 then
                        appendLine(row)
                    end
                    found = true
                    break
                end
            end
            if found then break end
        end
    end
    -- Generic cast and aura state, shared by all combat classes. These
    -- are observations only; the controller performs class-specific policy.
    local castName, _, _, _, _, castEnd = UnitCastingInfo('player')
    if type(castName) == 'string' and type(castEnd) == 'number' then
        local ms = math.max(0, math.min(20000, math.floor(castEnd-GetTime()*1000)))
        local record = table.concat({'CT', safe(castName,44),tostring(ms)}, '\t')
        if payloadBytes + string.len(record) + 1 <= CAPACITY - 20 then
            appendLine(record)
        end
    end
    for _, aura in ipairs({{'player','AP',UnitBuff}, {'target','AT',UnitDebuff}}) do
        if aura[3] and UnitExists(aura[1]) then
            for index = 1, 12 do
                local name = aura[3](aura[1], index)
                if not name then break end
                local record = table.concat({aura[2],safe(name,44)}, '\t')
                if payloadBytes + string.len(record) + 1 <= CAPACITY - 20 then
                    appendLine(record)
                end
            end
        end
    end
    if isTruncated then table.insert(lines, 'E\tTRUNCATED') end
    return table.concat(lines, '\n') .. '\n'
end

local sequence = 0
local function publish()
    local ok, data = pcall(tickData)
    if not ok then
        data = 'E\tLUA_ERROR\t' .. safe(data, 80) .. '\n'
    end
    if string.len(data) > CAPACITY then data = 'E\tPAYLOAD_TOO_LONG\n' end
    local length = string.len(data)
    local checksum = 0
    for i = 1, length do
        checksum = (checksum + i * string.byte(data, i)) % 65536
    end
    sequence = (sequence + 1) % 256
    for i = 1, 4 do setPixel(i, unpack(MAGIC[i])) end
    setPixel(5, 3, length % 256, math.floor(length / 256))
    setPixel(6, sequence, checksum % 256, math.floor(checksum / 256))
    local index = 7
    for i = 1, length, 3 do
        setPixel(index, string.byte(data, i) or 0,
            string.byte(data, i + 1) or 0, string.byte(data, i + 2) or 0)
        index = index + 1
    end
    -- Clear unused cells so old payload cannot be misinterpreted as current data.
    while index <= COLS * ROWS do
        setPixel(index, 0, 0, 0)
        index = index + 1
    end
end

local elapsedTime = 0
canvas:SetScript('OnUpdate', function(_, elapsed)
    elapsedTime = elapsedTime + elapsed
    -- Faster verified target/cast observations without changing WoW spell timing.
    if elapsedTime < 0.15 then return end
    elapsedTime = 0
    publish()
end)

-- Explicit read-only audit of ALL occupied bag slots, including those
-- intentionally omitted from the sale-candidate telemetry.
local function auditVendorSlot(bag, slot)
    local link = GetContainerItemLink(bag, slot)
    if not link then return end
    local _, qty, locked = GetContainerItemInfo(bag, slot)
    local name, _, quality, _, _, itemType, subtype, _, equipLoc, _, price = GetItemInfo(link)
    local quest = GetContainerItemQuestInfo and GetContainerItemQuestInfo(bag, slot)
    -- Plain strings avoid client-specific formatting and hyperlink parsing.
    local itemId = string.match(link, 'item:(%d+)') or '?'
    local message = tostring(bag)..'/'..tostring(slot)..' '..tostring(name or 'Uncached item')
        ..' (#'..itemId..') x'..tostring(qty or '?')
        ..' | quality '..tostring(quality or '?')
        ..' | '..tostring(itemType or '?')..'/'..tostring(subtype or '?')
        ..' '..tostring(equipLoc or '')..' | '..tostring(price or '?')..'c each'
        ..' | quest '..(quest and 'yes' or (GetContainerItemQuestInfo and 'no' or 'unknown'))
        ..(locked and ' | locked' or '')
    DEFAULT_CHAT_FRAME:AddMessage(message)
end

local function auditVendorBags()
    DEFAULT_CHAT_FRAME:AddMessage('WotLKBuddy bag audit: all occupied slots (read-only)')
    for bag=0,4 do
        for slot=1,(GetContainerNumSlots(bag) or 0) do
            local ok, err = pcall(auditVendorSlot, bag, slot)
            if not ok then
                DEFAULT_CHAT_FRAME:AddMessage('Bag '..tostring(bag)..' slot '..tostring(slot)..': audit error '..tostring(err))
            end
        end
    end
end

SLASH_WOTLKBUDDY1 = '/wbt'
SlashCmdList['WOTLKBUDDY'] = function(msg)
    if msg == 'hide' then
        canvas:Hide()
        DEFAULT_CHAT_FRAME:AddMessage('WotLKBuddy telemetry hidden (/wbt show to resume).')
    elseif msg == 'show' then
        canvas:Show()
        DEFAULT_CHAT_FRAME:AddMessage('WotLKBuddy telemetry visible.')
    elseif msg == 'vendor' then
        auditVendorBags()
    else
        DEFAULT_CHAT_FRAME:AddMessage('WotLKBuddy telemetry: /wbt show, /wbt hide, or /wbt vendor')
    end
end

-- Native WoW Goal/Action heads-up display. Unlike an external Tk window,
-- this remains visible in exclusive-fullscreen WoW and is independent of the
-- RGB telemetry canvas. Python sets only an integer journal quest ID and a
-- bounded fixed phase using allowlisted slash commands. Live action text
-- (combat, loot, walking, casting) comes from the game itself.
local statusFrame = CreateFrame('Frame', 'WotLKBuddyStatusHUD', UIParent)
statusFrame:SetWidth(370)
statusFrame:SetHeight(105)
statusFrame:ClearAllPoints()
-- Anchor below the RGB telemetry grid near the top center-right.
-- Relative anchoring follows the grid across UI scales and resolutions,
-- leaving the upper-left player/party portrait area unobstructed.
statusFrame:SetPoint('TOP', canvas, 'BOTTOM', 0, -10)
statusFrame:SetFrameStrata('HIGH')
statusFrame:EnableMouse(false)
statusFrame:SetBackdrop({bgFile='Interface\\Buttons\\WHITE8X8'})
statusFrame:SetBackdropColor(0.04, 0.06, 0.10, 0.88)
local goalText = statusFrame:CreateFontString(nil, 'OVERLAY', 'GameFontNormal')
goalText:SetPoint('TOPLEFT', statusFrame, 'TOPLEFT', 9, -9)
goalText:SetWidth(352)
goalText:SetJustifyH('LEFT')
local actionText = statusFrame:CreateFontString(nil, 'OVERLAY', 'GameFontHighlightSmall')
actionText:SetPoint('TOPLEFT', goalText, 'BOTTOMLEFT', 0, -7)
actionText:SetWidth(352)
actionText:SetJustifyH('LEFT')

local destinationText = statusFrame:CreateFontString(nil,'OVERLAY','GameFontHighlightSmall')
destinationText:SetPoint('TOPLEFT',actionText,'BOTTOMLEFT',0,-4)
destinationText:SetWidth(352)
destinationText:SetJustifyH('LEFT')
destinationText:SetText('')
SLASH_WOTLKBUDDYCOORDS1='/wbtcoords'
SlashCmdList['WOTLKBUDDYCOORDS']=function(msg)
    local x,y,z,d=string.match(msg or '', '^(-?%d+) (-?%d+) (-?%d+) (%d+)$')
    if not x then x,y,z=string.match(msg or '', '^(-?%d+) (-?%d+) (-?%d+)$') end
    x,y,z,d=tonumber(x),tonumber(y),tonumber(z),tonumber(d)
    if x and y and z and math.abs(x)<=100000 and math.abs(y)<=100000 and math.abs(z)<=100000 and (not d or d<=999999) then
        if d then
            destinationText:SetText(string.format('Destination XYZ: %d, %d, %d (%d yd)',x,y,z,d))
        else
            destinationText:SetText(string.format('Destination XYZ: %d, %d, %d',x,y,z))
        end
    end
end

-- Explicit native bag operation, separate from the telemetry publisher.
SLASH_WOTLKBUDDYBAG1='/wbtbag'
SlashCmdList['WOTLKBUDDYBAG']=function(msg)
    local src,slot,id,bag,old=string.match(msg or '', '^(%d+) (%d+) (%d+) (%d+) (%d+)$')
    src,slot,id,bag,old=tonumber(src),tonumber(slot),tonumber(id),tonumber(bag),tonumber(old)
    if not src or src>4 or not bag or bag<1 or bag>4 or src==bag or
            not slot or slot<1 or slot>36 or not id or id<1 or id>99999999 or
            not old or old>99999999 then return end
    if not GetCursorInfo or GetCursorInfo() or UnitAffectingCombat('player') or
            (InCombatLockdown and InCombatLockdown()) or UnitIsDeadOrGhost('player') then return end
    if not PickupContainerItem or not PickupInventoryItem or not ClearCursor then return end
    local link=GetContainerItemLink(src,slot)
    local equipped=GetInventoryItemLink('player',19+bag)
    local actual=link and tonumber(string.match(link,'item:(%d+)'))
    local oldId=equipped and tonumber(string.match(equipped,'item:(%d+)')) or 0
    local _,_,locked=GetContainerItemInfo(src,slot)
    if actual~=id or oldId~=old or locked or not GetItemFamily or GetItemFamily(link)~=0 then return end
    if equipped and GetItemFamily(equipped)~=0 then return end
    local name,_,_,_,required,_,_,_,equipLoc=GetItemInfo(link)
    local capacity=observedBagSize(link)
    if not name or equipLoc~='INVTYPE_BAG' or (required or 0)>UnitLevel('player') or
            not capacity or capacity<=(GetContainerNumSlots(bag) or 0) then return end
    PickupContainerItem(src,slot)
    local kind,cursorId=GetCursorInfo()
    if kind=='item' and tonumber(cursorId)==id then
        PickupInventoryItem(19+bag)
    end
    if GetCursorInfo() then ClearCursor() end
end

local hudQuestId = 0
local hudQuestName = ''
local hudPhase = 'idle'
local hudTravelKind = ''
local hudTravelName = ''
local hudActivity = ''
-- BEGIN HUD STATIONARY WORK
-- The timer measures age of a real Python checkpoint, not process liveness.
local hudWorkKind, hudWorkDone, hudWorkTotal = '', 0, 0
local hudWorkSince, hudWorkAt = 0, 0
local workLabels = {
    routes='Searching alternate firing positions',
    patrol='Waiting for patrol changes (8 sec)',
    reclaim='Evaluating resurrection sites',
    reclaimwait='Watching for safe resurrection',
    ghostroute='Searching alternate corpse routes'
}
local workText = statusFrame:CreateFontString(nil,'OVERLAY','GameFontHighlightSmall')
workText:SetPoint('TOPLEFT',destinationText,'BOTTOMLEFT',0,-4)
workText:SetWidth(352)
workText:SetJustifyH('LEFT')
workText:SetText('')
SLASH_WOTLKBUDDYWORK1 = '/wbtwork'
SlashCmdList['WOTLKBUDDYWORK'] = function(message)
    local kind,done,total = string.match(message or '', '^(%a+) (%d+) (%d+)$')
    done,total=tonumber(done),tonumber(total)
    if not done or not total or done>9999 or total>9999 then return end
    if kind=='clear' then
        hudWorkKind=''
        workText:SetText('')
    elseif workLabels[kind] then
        if hudWorkKind~=kind then hudWorkSince=GetTime() end
        hudWorkKind,hudWorkDone,hudWorkTotal=kind,done,total
        hudWorkAt=GetTime()
        statusFrame:Show()
    end
end
local function updateWorkText()
    if hudWorkKind=='' then return end
    local age=math.max(0,math.floor(GetTime()-hudWorkAt))
    local duration=math.max(0,math.floor(GetTime()-hudWorkSince))
    local count=hudWorkTotal>0 and string.format('%d/%d | ',hudWorkDone,hudWorkTotal) or ''
    if age>=15 then
        workText:SetText(string.format('%s%d sec | No script update for %d sec',count,duration,age))
        workText:SetTextColor(1,0.65,0.25)
    else
        workText:SetText(string.format('%s%d sec | Last update %d sec ago',count,duration,age))
        workText:SetTextColor(0.6,0.9,0.6)
    end
end
-- END HUD STATIONARY WORK

-- BEGIN HUD ACTIVITY PRIORITY
local priorityText = statusFrame:CreateFontString(nil,'OVERLAY','GameFontHighlightSmall')
priorityText:SetPoint('TOPLEFT',workText,'BOTTOMLEFT',0,-4)
priorityText:SetWidth(352)
priorityText:SetJustifyH('LEFT')
priorityText:SetText('')
local priorityLabels = {
    objective='Active quest objective', delivery='Quest reward / delivery',
    pickup='Eligible quest offer', training='Due class training', firstaid='First Aid service'
}
SLASH_WOTLKBUDDYPRIORITY1='/wbtpriority'
SlashCmdList['WOTLKBUDDYPRIORITY']=function(message)
    local kind, raw = string.match(message or '', '^(%a+) (%w+)$')
    if kind=='clear' and raw=='unknown' then priorityText:SetText(''); return end
    local label=priorityLabels[kind]
    if not label then return end
    if raw=='unknown' then
        priorityText:SetText('Priority: '..label..' | distance unknown')
    elseif raw and string.match(raw,'^%d+$') and string.len(raw)<=6 then
        priorityText:SetText('Priority: '..label..' | start ~'..raw..' yd')
    else return end
    statusFrame:Show()
end
-- END HUD ACTIVITY PRIORITY

local hudLastAction = ''
local hudLastActive = 0
local phaseLabels = {
    idle='Waiting for next goal',
    hunt='Complete quest objectives',
    turnin='Turn in completed quest',
    quests='Accept available quests',
    train='Visit class trainer',
    gear='Check and equip upgrades',
    vendor='Visit merchant'
}
local function setQuestGoal(id)
    if hudQuestId ~= id then
        priorityText:SetText('')
        hudTravelKind, hudTravelName = '', ''
        hudActivity = ''
    end
    hudQuestId = id
    hudQuestName = ''
    if id > 0 and GetNumQuestLogEntries and GetQuestLogTitle then
        for i=1, GetNumQuestLogEntries() do
            local title, _, _, _, isHeader, _, _, _, qid =
                GetQuestLogTitle(i)
            if not isHeader and qid == id and type(title) == 'string' then
                hudQuestName = title
                break
            end
        end
    end
    if id > 0 and hudQuestName == '' then
        hudQuestName = 'Quest ' .. tostring(id)
    end
end
SLASH_WOTLKBUDDYGOAL1 = '/wbtgoal'
SlashCmdList['WOTLKBUDDYGOAL'] = function(message)
    local id = tonumber(message or '')
    if not id or id ~= math.floor(id) or id < 0 or id > 999999 then return end
    setQuestGoal(id)
    statusFrame:Show()
end
SLASH_WOTLKBUDDYPHASE1 = '/wbtphase'
SlashCmdList['WOTLKBUDDYPHASE'] = function(message)
    if phaseLabels[message or ''] then
        if hudPhase ~= message or message=='idle' then
            priorityText:SetText('')
            hudTravelKind, hudTravelName = '', ''
            hudActivity = ''
            destinationText:SetText('')
        end
        hudPhase = message
        statusFrame:Show()
    end
end

SLASH_WOTLKBUDDYSTATUS1 = '/wbtstatus'
SlashCmdList['WOTLKBUDDYSTATUS'] = function(message)
    local phase,id=string.match(message or '', '^(%a+) (%d+)$')
    id=tonumber(id)
    if not phaseLabels[phase or ''] or not id or id>999999 then return end
    SlashCmdList['WOTLKBUDDYGOAL'](tostring(id))
    SlashCmdList['WOTLKBUDDYPHASE'](phase)
end

-- BEGIN HUD NAVIGATION CONTEXT
-- These are presentation-only strings. They never influence targeting,
-- movement, quest telemetry, combat, or spell casts.
local function travelActionLabel(kind, target, questName)
    if kind == 'enemies' then
        return 'Navigating to ' ..
            ((questName and questName ~= '' and questName) or 'quest') .. ' enemies'
    elseif kind == 'npc' and target and target ~= '' then
        return 'Navigating to ' .. target
    elseif kind == 'deathrun' then
        return 'Navigating to own corpse'
    elseif kind == 'corpse' then
        return 'Navigating to quest corpse'
    elseif kind == 'firing' then
        return 'Navigating to firing position'
    elseif kind == 'planning' then
        return 'Planning a route around nearby enemies'
    elseif kind == 'retreat' then
        return 'Retreating to change approach'
    elseif kind == 'detour' then
        return 'Moving around enemy group'
    end
    return nil
end

SLASH_WOTLKBUDDYTRAVEL1 = '/wbttravel'
SlashCmdList['WOTLKBUDDYTRAVEL'] = function(message)
    if message == 'activityclear' then
        hudActivity = ''
    elseif message == 'assess' or message == 'range' then
        hudActivity = message
    elseif message == 'clear' then
        hudTravelKind, hudTravelName = '', ''
        hudActivity = ''
        destinationText:SetText('')
    elseif message == 'enemies' or message == 'corpse' or
            message == 'firing' or message == 'deathrun' or
            message == 'planning' or message == 'retreat' or message == 'detour' then
        hudTravelKind, hudTravelName = message, ''
    else
        -- Accept only a bounded NPC name, not an arbitrary Lua expression
        -- or command string. Names originate in validated quest profiles.
        local npc = string.match(message or '', "^npc ([A-Za-z][A-Za-z '%-]*)$")
        if not npc or string.len(npc) > 64 then return end
        hudTravelKind, hudTravelName = 'npc', npc
    end
    statusFrame:Show()
end
local tacticalLabels = {
    assess='Assessing nearby enemies and linked pull',
    range='Target out of range; adjusting approach'
}
SLASH_WOTLKBUDDYACTIVITY1 = '/wbtaction'
SlashCmdList['WOTLKBUDDYACTIVITY'] = function(message)
    if message == 'clear' then
        hudActivity = ''
    elseif tacticalLabels[message] then
        hudActivity = message
    else
        return
    end
    statusFrame:Show()
end
-- END HUD NAVIGATION CONTEXT

local statusElapsed = 0
statusFrame:SetScript('OnUpdate', function(_, elapsed)
    statusElapsed = statusElapsed + elapsed
    if statusElapsed < 0.20 then return end
    statusElapsed = 0
    if hudQuestId > 0 and hudQuestName == ('Quest '..hudQuestId) then
        setQuestGoal(hudQuestId)
    end
    local goal = phaseLabels[hudPhase] or phaseLabels.idle
    if hudQuestId > 0 then
        goal = goal .. ': ' .. hudQuestName
    end
    goalText:SetText('Goal: ' .. string.sub(goal, 1, 65))
    local action = phaseLabels[hudPhase] or 'Standing by'
    if UnitIsDeadOrGhost('player') then
        action = (UnitIsGhost('player') and (workLabels[hudWorkKind] or travelActionLabel(hudTravelKind, hudTravelName, hudQuestName) or 'Ghost: recovering corpse')) or 'Dead: awaiting spirit release'
    elseif LootFrame and LootFrame:IsShown() then
        action = 'Looting corpse'
    elseif ClassTrainerFrame and ClassTrainerFrame:IsShown() then
        action = 'Training Mage spells'
    elseif UnitCastingInfo and UnitCastingInfo('player') then
        local spell = UnitCastingInfo('player')
        action = 'Casting ' .. tostring(spell)
    elseif UnitChannelInfo and UnitChannelInfo('player') then
        local spell = UnitChannelInfo('player')
        action = 'Channeling ' .. tostring(spell)
    elseif UnitAffectingCombat('player') then
        action = 'Combat'
    elseif hudWorkKind~='' then
        action=workLabels[hudWorkKind]
    elseif tacticalLabels[hudActivity] then
        action = tacticalLabels[hudActivity]
    elseif travelActionLabel(hudTravelKind, hudTravelName, hudQuestName) then
        -- Keep the actual destination visible during paused Detour movement,
        -- steering corrections, and proactive hostile scans. GetUnitSpeed
        -- drops to zero during those pauses and must not hide the goal.
        action = travelActionLabel(hudTravelKind, hudTravelName, hudQuestName)
    elseif GetUnitSpeed and (GetUnitSpeed('player') or 0) > 0.2 then
        action = travelActionLabel(
            hudPhase == 'hunt' and 'enemies' or '', '', hudQuestName
        ) or 'Navigating'
    elseif hudPhase == 'hunt' then
        action = 'Searching for quest enemies'
    elseif hudPhase == 'turnin' then
        action = 'Interacting with quest giver'
    end
    updateWorkText()
    if action ~= hudLastAction then
        hudLastAction = action
        hudLastActive = GetTime()
        actionText:SetText('Action: ' .. string.sub(action, 1, 67))
    end
end)
statusFrame:Hide()
SLASH_WOTLKBUDDYHUD1 = '/wbthud'
SlashCmdList['WOTLKBUDDYHUD'] = function(message)
    if message == 'show' then statusFrame:Show()
    elseif message == 'hide' then statusFrame:Hide() end
end

queryCompletions()
publish()
)
    bag,slot,id,inv=tonumber(bag),tonumber(slot),tonumber(id),tonumber(inv)
    if not bag or bag>4 or not slot or slot<1 or slot>36 or not id or id<1 or
            id>99999999 or not equipSlots[inv] or not safeEquipState() or
            equipmentPopup()~=0 or not GetContainerItemLink or not EquipItemByName then return end
    local link=GetContainerItemLink(bag,slot)
    if not link or tonumber(string.match(link,'item:(%d+)'))~=id then return end
    pendingEquipBind={guid=UnitGUID('player'),id=id,inv=inv,untilTime=GetTime()+20}
    EquipItemByName(id,inv)
end
SLASH_WOTLKBUDDYEQUIPCONFIRM1='/wbtequipconfirm'
SlashCmdList['WOTLKBUDDYEQUIPCONFIRM']=function(message)
    local index,id,inv=string.match(message or '', '^(%d+) (%d+) (%d+)
SLASH_WOTLKBUDDYREPAIR1 = '/wbtrepair'
SlashCmdList['WOTLKBUDDYREPAIR'] = function(message)
    local entry,budget=string.match(message or '', '^(%d+) (%d+)$')
    entry,budget=tonumber(entry),tonumber(budget)
    if not entry or entry<1 or entry>=16777216 or not budget or
            budget<1 or budget>1000000 or UnitIsDeadOrGhost('player') or
            UnitAffectingCombat('player') or (InCombatLockdown and InCombatLockdown()) or
            not (MerchantFrame and MerchantFrame:IsShown()) or
            not (CanMerchantRepair and GetRepairAllCost and RepairAllItems and GetMoney) then return end
    if MerchantFrame.selectedTab and MerchantFrame.selectedTab~=1 then return end
    local guid=UnitGUID('target') or ''
    if not string.match(guid,'^0x[Ff]130%x%x%x%x%x%x%x%x%x%x%x%x$') or
            tonumber(string.sub(guid,7,12),16)~=entry then return end
    local capable=CanMerchantRepair()
    if capable~=true and capable~=1 then return end
    local cost,canRepair=GetRepairAllCost()
    if (canRepair==true or canRepair==1) and type(cost)=='number' and
            cost>0 and cost<=budget and cost<=GetMoney() then
        RepairAllItems()
    end
end
-- END VERIFIED EQUIPMENT REPAIR

-- BEGIN SPELLBOOK PROBE HELPER
-- Legacy WotLK clients can expose GetSpellName but lack
-- GetSpellBookItemInfo. Use the exact spellbook slot plus GetSpellLink's
-- spell ID as a fallback; never infer a spell ID from its name alone.
local function resolveSpellbook(name)
    if name == '' then return 0, 0, 'NO_REQUEST', 0 end
    local bookType = BOOKTYPE_SPELL or 'spell'
    if not GetSpellName and not GetSpellInfo then
        return 0, 0, 'NO_NAME_API', 0
    end
    local bestIndex, bestId, matches = 0, 0, 0
    local tabsAvailable = GetNumSpellTabs and GetSpellTabInfo
    local scanned = 0

    local function inspect(index)
        if index < 1 or index > 500 then return end
        local spellName = GetSpellName and GetSpellName(index, bookType)
        if not spellName and GetSpellInfo then
            spellName = GetSpellInfo(index, bookType)
        end
        if spellName ~= name then return end
        matches = matches + 1
        local id = nil
        if GetSpellBookItemInfo then
            local kind, itemId = GetSpellBookItemInfo(index, bookType)
            if (kind == 'SPELL' or kind == 'spell') and
                    type(itemId) == 'number' then
                id = itemId
            end
        end
        local validBookId = type(id) == 'number' and
            id > 0 and id == math.floor(id) and id < 2147483648 and
            GetSpellInfo and GetSpellInfo(id) == name
        if not validBookId and GetSpellLink then
            local link, linkedId = GetSpellLink(index, bookType)
            if type(linkedId) == 'number' then
                id = linkedId
            elseif type(link) == 'string' then
                id = tonumber(string.match(link, '|Hspell:(%d+)'))
            end
        end
        -- A linked or book-item ID must resolve back to the exact spell
        -- name. This prevents placing a wrong spell from a mismatched slot.
        if type(id) == 'number' and id == math.floor(id) and
                id > 0 and id < 2147483648 and GetSpellInfo and
                GetSpellInfo(id) == name then
            bestIndex, bestId = index, id
        end
    end

    if tabsAvailable then
        for tab = 1, math.min(12, GetNumSpellTabs() or 0) do
            local _, _, offset, count = GetSpellTabInfo(tab)
            local first = math.max(1, (offset or 0) + 1)
            local last = math.min(500, (offset or 0) + (count or 0))
            for index = first, last do
                scanned = scanned + 1
                inspect(index)
            end
        end
    end
    -- Some private 3.3.5a builds do not expose usable spell tabs. Search
    -- a bounded number of actual book slots instead (read-only).
    if scanned == 0 or matches == 0 then
        for index = 1, 160 do inspect(index) end
    end
    if bestIndex > 0 then return bestIndex, bestId, 'OK', matches end
    if matches > 0 then return 0, 0, 'NO_ID', matches end
    return 0, 0, 'NO_MATCH', 0
end
-- END SPELLBOOK PROBE HELPER

-- BEGIN ACTION SPELL IDENTITY AUDIT
-- Read-only: an action's numeric GetActionInfo value is NOT treated as
-- an authoritative spell ID on legacy/modified 3.3.5a clients. Compare
-- both a database spell ID and an exact player spellbook slot separately.
-- The icon checks are diagnostic only and never authorize key presses.
local function auditActionIdentity(actionSlot, rawId)
    local function query(func, ...)
        if type(func) ~= 'function' then return nil, nil, nil end
        local ok, a, b, c = pcall(func, ...)
        if not ok then return nil, nil, nil end
        return a, b, c
    end
    local bookType = BOOKTYPE_SPELL or 'spell'
    local rawName, _, rawIcon = query(GetSpellInfo, rawId)
    local bookName, _, bookIcon = query(GetSpellInfo, rawId, bookType)
    if not bookName then
        bookName = query(GetSpellName, rawId, bookType)
    end
    local link, linkedId = query(GetSpellLink, rawId, bookType)
    if type(linkedId) ~= 'number' and type(link) == 'string' then
        linkedId = tonumber(string.match(link, '|Hspell:(%d+)'))
    end
    local itemKind, itemId = query(GetSpellBookItemInfo, rawId, bookType)
    local resolved = 0
    for pass = 1, 2 do
        local candidate = pass == 1 and linkedId or itemId
        if type(candidate) == 'number' and candidate > 0 and
                candidate == math.floor(candidate) and
                candidate < 2147483648 and bookName then
            local candidateName = query(GetSpellInfo, candidate)
            if candidateName == bookName and
                    (candidate == linkedId or itemKind == 'SPELL' or
                     itemKind == 'spell') then
                resolved = candidate
                break
            end
        end
    end
    local actionIcon = query(GetActionTexture, actionSlot)
    local function matchIcon(expected)
        if not actionIcon or not expected then return '-1' end
        return tostring(actionIcon) == tostring(expected) and '1' or '0'
    end
    if not bookIcon and resolved > 0 then
        local _, _, resolvedIcon = query(GetSpellInfo, resolved)
        bookIcon = resolvedIcon
    end
    return rawName or '', bookName or '', resolved,
        matchIcon(rawIcon), matchIcon(bookIcon)
end
-- BEGIN VERIFIED ACTION SPELL RESOLVER
-- On stock clients the raw GetActionInfo value can be a spell database ID.
-- On this actual 3.3.5a client it is a spellBOOK slot, e.g. raw 9 -> 133.
-- Both interpretations must agree with the *visible action icon* and an
-- independently named spell. A conflict or absent icon is not a safe action.
local function resolveActionSpell(actionIndex, rawId)
    if type(rawId) ~= 'number' or rawId < 1 or
            rawId >= 2147483648 or rawId ~= math.floor(rawId) then
        return nil, nil
    end
    local dbName, bookName, bookId, dbIconMatch, bookIconMatch =
        auditActionIdentity(actionIndex, rawId)
    local dbId = dbIconMatch == '1' and dbName ~= '' and rawId or nil
    local slotId = bookIconMatch == '1' and bookName ~= '' and
        type(bookId) == 'number' and bookId > 0 and bookId or nil
    -- Shared spell textures can obscure identity: never choose a winner
    -- when two *different* valid spell IDs both match the icon.
    if dbId and slotId and dbId ~= slotId then
        return nil, nil
    end
    local spellId = slotId or dbId
    local name = slotId and bookName or dbName
    if not spellId or name == '' or not GetSpellInfo then
        return nil, nil
    end
    local ok, authoritativeName = pcall(GetSpellInfo, spellId)
    if not ok or authoritativeName ~= name then
        return nil, nil
    end
    return spellId, name
end
-- END VERIFIED ACTION SPELL RESOLVER

-- END ACTION SPELL IDENTITY AUDIT

-- Observe the actual visible button's action index and tooltip independently
-- of the legacy spellbook-ID interpretation. No action write on other pages.
local barTooltip
local bagTooltip
local bagSizes={}
local function observedBagSize(link)
    if bagSizes[link] then return bagSizes[link] end
    if not bagTooltip then
        local ok,tip=pcall(CreateFrame,'GameTooltip','WotLKBuddyBagSizeTooltip',UIParent,'GameTooltipTemplate')
        if not ok or not tip then return nil end
        bagTooltip=tip
    end
    if not bagTooltip.SetHyperlink then return nil end
    bagTooltip:SetOwner(UIParent,'ANCHOR_NONE')
    bagTooltip:ClearLines()
    local ok=pcall(bagTooltip.SetHyperlink,bagTooltip,link)
    local size
    if ok then
        for i=2,math.min(bagTooltip:NumLines() or 0,12) do
            local row=_G['WotLKBuddyBagSizeTooltipTextLeft'..i]
            local value=row and row:GetText()
            local n=value and tonumber(string.match(value,'^(%d+) Slot Bag$'))
            if n and n>=1 and n<=36 then size=n; break end
        end
    end
    bagTooltip:Hide()
    if size then bagSizes[link]=size end
    return size
end
local managedMageSpells = {
    Fireball=true, Frostbolt=true, ['Fire Blast']=true,
    ['Arcane Intellect']=true, ['Frost Armor']=true,
    Polymorph=true, ['Frost Nova']=true
}
local function visibleBarIdentity(button)
    if not GetActionBarPage or GetActionBarPage() ~= 1 then return nil end
    local frame = _G['ActionButton' .. button]
    if not frame or not GetActionInfo then return nil end
    if GetBonusBarOffset and GetBonusBarOffset()~=0 then return nil end
    -- Empty HD buttons can be hidden and have action=0/nil after PickupAction.
    -- Verify the logical page-one slot independently before requiring a visible icon.
    local baseKind,baseId=GetActionInfo(button)
    if (not baseKind or baseKind=='empty') and (not baseId or baseId==0) and
            (not HasAction or not HasAction(button)) and frame.GetID and frame:GetID()==button then
        local assigned=tonumber(frame.action)
        local attribute=frame.GetAttribute and tonumber(frame:GetAttribute('action'))
        if (not assigned or assigned==0 or assigned==button) and
                (not attribute or attribute==0 or attribute==button) then
            return 'empty',0,''
        end
    end
    if not frame:IsShown() then return nil end
    local actual = tonumber(frame.action)
    if frame.GetAttribute then
        local value=tonumber(frame:GetAttribute('action'))
        if value and actual and value~=actual then return nil end
        actual=actual or value
    end
    if ActionButton_GetPagedID then
        local ok,value=pcall(ActionButton_GetPagedID,frame)
        value=ok and tonumber(value) or nil
        if value and actual and actual~=value then return nil end
        actual=actual or value
    end
    if not actual and frame.GetID and frame:GetID()==button and
            (not GetBonusBarOffset or GetBonusBarOffset()==0) then actual=button end
    if actual~=button then return nil end
    local kind, rawId = GetActionInfo(actual)
    if not kind then return 'empty', 0, '' end
    if kind == 'item' and type(rawId)=='number' and rawId>0 and GetItemInfo then
        local name,_,_,_,_,itemType,subtype=GetItemInfo(rawId)
        if name and itemType=='Consumable' and subtype=='Food & Drink' then
            return 'fooddrink', rawId, name
        end
    end
    if kind ~= 'spell' then return kind, 0, '' end
    if not barTooltip then
        local ok, tip = pcall(CreateFrame,'GameTooltip','WotLKBuddyBarIdentityTooltip',UIParent,'GameTooltipTemplate')
        if not ok then return nil end
        barTooltip = tip
    end
    if not barTooltip.SetAction then return nil end
    barTooltip:SetOwner(UIParent,'ANCHOR_NONE')
    barTooltip:ClearLines()
    local ok = pcall(barTooltip.SetAction,barTooltip,actual)
    local line = _G['WotLKBuddyBarIdentityTooltipTextLeft1']
    local shown = ok and line and line:GetText() or nil
    local right=_G['WotLKBuddyBarIdentityTooltipTextRight1']
    local rank=right and right:GetText() or nil
    barTooltip:Hide()
    if not shown or shown=='' then return nil end
    -- The tooltip is independent of the raw DB-ID vs book-slot ambiguity.
    -- Match its name and (when available) rank against both icon-audited IDs.
    local dbName,bookName,bookId,dbOK,bookOK=auditActionIdentity(actual,rawId)
    local ids={}
    local function candidate(id,name,iconOK)
        if type(id)~='number' or id<=0 or name~=shown or iconOK~='1' then return end
        local n,r=GetSpellInfo(id)
        if n==shown and (not rank or rank=='' or not string.find(rank,'Rank',1,true) or r==rank) then ids[id]=true end
    end
    candidate(rawId,dbName,dbOK)
    candidate(bookId,bookName,bookOK)
    local chosen,count=nil,0
    for id in pairs(ids) do chosen=id;count=count+1 end
    if count~=1 then return nil end
    return 'spell',chosen,shown
end
local barEditEnabled = false
SLASH_WOTLKBUDDYBAR1 = '/wbtbar'
SlashCmdList['WOTLKBUDDYBAR'] = function(message)
    -- Commands come from the explicitly enabled keyboard controller.
    if UnitAffectingCombat('player') or UnitIsDeadOrGhost('player') then return end
    if message == 'inspect' then barEditEnabled = true; return end
    local op,b,sid,newId=string.match(message,'^(%a+) (%d+) (%d+) (%d+)$')
    if not op then op,b,sid=string.match(message,'^(%a+) (%d+) (%d+)$') end
    local button, spellId = tonumber(b), tonumber(sid)
    if not barEditEnabled or not button or button<1 or button>10 or not spellId
            or spellId<1 or not GetCursorInfo or GetCursorInfo() then return end
    local kind, observedId, name = visibleBarIdentity(button)
    if op == 'clear' and kind=='fooddrink' and observedId==spellId and PickupAction and ClearCursor then
        PickupAction(button)
        ClearCursor()
    elseif op == 'clear' and kind == 'spell' and observedId == spellId then
        -- Only remove an unwanted spell or an independently verified duplicate.
        local duplicate = false
        for i=1,10 do
            if i~=button then
                local k,id,n=visibleBarIdentity(i)
                if k=='spell' and n==name and slotHasDigitBinding(i) then duplicate=true end
            end
        end
        if (not managedMageSpells[name] or duplicate) and PickupAction and ClearCursor then
            PickupAction(button)
            ClearCursor()
        end
    elseif op=='upgrade' and kind=='spell' and observedId==spellId and managedMageSpells[name] and slotHasDigitBinding(button) then
        local index,id=resolveSpellbook(name)
        if index>0 and id==tonumber(newId) and id~=observedId and PickupSpell and PlaceAction and ClearCursor then
            local _,oldRank=GetSpellInfo(observedId)
            local _,newRank=GetSpellInfo(id)
            local oldN=tonumber(string.match(oldRank or '', '%d+')) or 0
            local newN=tonumber(string.match(newRank or '', '%d+')) or 0
            if newN>oldN then
                PickupSpell(index,BOOKTYPE_SPELL or 'spell')
                if GetCursorInfo()=='spell' then PlaceAction(button) end
                ClearCursor()
            end
        end
    elseif op == 'put' and kind == 'empty' and slotHasDigitBinding(button) then
        local wanted = GetSpellInfo and GetSpellInfo(spellId)
        if not wanted or not managedMageSpells[wanted] then return end
        for i=1,10 do
            local k,id,n=visibleBarIdentity(i)
            if k=='spell' and n==wanted then return end
            if not k then
                -- An ambiguous unrelated button must not prevent placing a
                -- learned spell into a separately verified empty button.
                local rawKind,rawId=GetActionInfo(i)
                if rawKind=='spell' then
                    local dbName,bookName=auditActionIdentity(i,rawId)
                    if (not dbName or dbName=='') and (not bookName or bookName=='') then return end
                    if dbName==wanted or bookName==wanted then return end
                elseif not rawKind then return end
            end
        end
        local index, id = resolveSpellbook(wanted)
        if index>0 and id==spellId and PickupSpell and PlaceAction and ClearCursor then
            PickupSpell(index,BOOKTYPE_SPELL or 'spell')
            if GetCursorInfo()=='spell' then PlaceAction(button) end
            ClearCursor()
        end
    end
end

-- HD clients can expose a separate starting-area map (DeathknellStart)
-- whose yard dimensions differ from the standard Tirisfal map. Select
-- the actual parent map before reading *either* normalized position.
local tirisfalMapIndex = nil
local function selectGhostMap()
    SetMapToCurrentZone()
    if not GetMapInfo or GetMapInfo() ~= 'DeathknellStart' then return end
    if not SetMapZoom or not GetMapZones then return end
    -- WotLK Eastern Kingdoms is continent index 2. Verify the actual
    -- texture token rather than assuming the localized name or zone index.
    if tirisfalMapIndex then
        SetMapZoom(2, tirisfalMapIndex)
        if GetMapInfo() == 'Tirisfal' then return end
        tirisfalMapIndex = nil
    end
    local names = {GetMapZones(2)}
    for index = 1, #names do
        if names[index] == 'Tirisfal Glades' then
            SetMapZoom(2, index)
            if GetMapInfo() == 'Tirisfal' then
                tirisfalMapIndex = index
                return
            end
        end
    end
    -- Localized or custom zone names: discover the canonical texture once.
    for index = 1, #names do
        SetMapZoom(2, index)
        if GetMapInfo() == 'Tirisfal' then
            tirisfalMapIndex = index
            return
        end
    end
    SetMapToCurrentZone()
end

local recentKills = {}
local killSequence = 0
local lootSequence = 0
local killFrame = CreateFrame('Frame')
killFrame:RegisterEvent('COMBAT_LOG_EVENT_UNFILTERED')
killFrame:RegisterEvent('LOOT_OPENED')
killFrame:SetScript('OnEvent', function(_, event, ...)
    if event == 'LOOT_OPENED' then lootSequence = lootSequence + 1; return end
    -- Original 3.3.5a combat log arguments (no modern hideCaster/raidFlags).
    local timestamp, subevent, sourceGUID, sourceName, sourceFlags, destGUID, destName = ...
    if subevent == 'PARTY_KILL' and sourceGUID == UnitGUID('player') and
            type(destGUID) == 'string' and string.match(destGUID, '^0x[Ff]130%x%x%x%x%x%x%x%x%x%x%x%x$') then
        killSequence = killSequence + 1
        table.insert(recentKills, {seq=killSequence, guid=destGUID, name=destName or '', time=GetTime()})
        while #recentKills > 12 do table.remove(recentKills, 1) end
    end
end)

-- BEGIN TRAINER SERVICE AUDIT
local function trainerServiceRows()
    local total = GetNumTrainerServices() or 0
    local services = {}
    local available, unavailable, used, headers, collapsed, unknown = 0,0,0,0,0,0
    for i=1,math.min(total,10000) do
        local name, rank, category, expanded = GetTrainerServiceInfo(i)
        if category == 'available' and name then
            available = available + 1
            local cost = GetTrainerServiceCost and GetTrainerServiceCost(i)
            local required = GetTrainerServiceLevelReq and GetTrainerServiceLevelReq(i)
            if type(cost)=='number' and cost>=0 and type(required)=='number' and required>=0 then
                table.insert(services, table.concat({'Y', tostring(i), safe(name,55),
                    safe(rank,25), tostring(cost), tostring(required)}, '\t'))
            end
        elseif category == 'unavailable' then unavailable = unavailable + 1
        elseif category == 'used' then used = used + 1
        elseif category == 'header' then
            headers = headers + 1
            if not expanded or expanded==0 then collapsed = collapsed + 1 end
        else unknown = unknown + 1 end
    end
    local filter = GetTrainerServiceTypeFilter and GetTrainerServiceTypeFilter('available')
    local enabled = (filter==true or filter==1) and 1 or 0
    local complete = (total<=10000 and unknown==0 and available==#services and
                      collapsed==0 and enabled==1) and 1 or 0
    local audit = {total,available,unavailable,used,headers,collapsed,unknown,enabled,complete}
    return services, audit
end
-- END TRAINER SERVICE AUDIT

local function tickData()
    if GetTime() < completionRefreshUntil then queryCompletions() end
    local lines = {}
    local isTruncated = false
    local payloadBytes = 0
    -- Always reserve room for a terminal truncation marker.
    local function appendLine(line)
        if payloadBytes + string.len(line) + 1 > CAPACITY - 20 then
            isTruncated = true
            return false
        end
        table.insert(lines, line)
        payloadBytes = payloadBytes + string.len(line) + 1
        return true
    end
    local hp = UnitHealth('player') or 0
    local maxhp = UnitHealthMax('player') or 0
    -- Keep player and corpse markers on the same zone map. Do not change
    -- a world map the player is currently inspecting.
    local ghostMap = UnitIsGhost('player') and SetMapToCurrentZone and
        not (WorldMapFrame and WorldMapFrame:IsShown())
    if ghostMap then selectGhostMap() end
    local px, py = GetPlayerMapPosition('player')
    local guid = UnitGUID('player') or ''
    local zone = GetZoneText() or ''
    local combat = UnitAffectingCombat('player') and 1 or 0
    local dead = UnitIsDeadOrGhost('player') and 1 or 0
    local target = UnitExists('target') and (UnitGUID('target') or '') or ''
    local playerLine = table.concat({
        'P', safe(UnitName('player'), 50), safe(guid, 32),
        tostring(UnitLevel('player') or 0), tostring(hp), tostring(maxhp),
        tostring(combat), tostring(dead),
        string.format('%.5f', px or 0), string.format('%.5f', py or 0),
        tostring(GetCurrentMapContinent() or 0), tostring(GetCurrentMapZone() or 0),
        safe(zone, 55), safe(target, 32),
        safe(UnitName('target'), 50),
    }, '\t')
    appendLine(playerLine)
    if UnitXP and UnitXPMax then
        appendLine(table.concat({'PX', tostring(UnitXP('player') or 0),
            tostring(UnitXPMax('player') or 0)}, '\t'))
    end
    appendLine('LK\t' .. tostring(lootSequence))
    for i = #recentKills, 1, -1 do
        local k = recentKills[i]
        if GetTime()-k.time <= 90 then
            appendLine(table.concat({'KD',tostring(k.seq),safe(k.guid,32),safe(k.name,50)}, '\t'))
        end
    end
    -- Ghost is distinct from an unreleased corpse; only expose UI state.
    local ghost = UnitIsGhost('player') and 1 or 0
    local release = 0
    local retrieve = 0
    for i = 1, (STATICPOPUP_NUMDIALOGS or 4) do
        local popup = _G['StaticPopup' .. i]
        local button = _G['StaticPopup' .. i .. 'Button1']
        if popup and popup:IsShown() and button and button:IsEnabled() then
            if popup.which == 'DEATH' then release = 1 end
            if popup.which == 'RECOVER_CORPSE' then retrieve = 1 end
        end
    end
    local deathFields = {'DS', tostring(ghost), tostring(release), tostring(retrieve)}
    if ghostMap and GetCorpseMapPosition and GetMapInfo and
            (not GetCurrentMapDungeonLevel or (GetCurrentMapDungeonLevel() or 0) == 0) then
        local mapName = GetMapInfo()
        local cx, cy = GetCorpseMapPosition()
        local function validXY(x, y)
            return type(x) == 'number' and type(y) == 'number' and
                x >= 0 and x <= 1 and y >= 0 and y <= 1 and (x ~= 0 or y ~= 0)
        end
        if mapName and string.match(mapName, '^[A-Za-z0-9_]+$') and
                validXY(cx, cy) and validXY(px, py) then
            table.insert(deathFields, mapName)
            table.insert(deathFields, string.format('%.7f', cx))
            table.insert(deathFields, string.format('%.7f', cy))
        end
    end
    appendLine(table.concat(deathFields, '\t'))
    -- Optional, read-only WorldFrame hover: a name is only exported if the
    -- cursor is over the 3-D world, not a bag/chat/tooltip/action bar region.
    -- Python correlates this with a double-observed GO template/GUID and
    -- world distance before permitting any right-click.
    local hoveredWorldName, hoveredGuid, hoveredDead = '', '', '0'
    if GetMouseFocus and GetMouseFocus() == WorldFrame and
            GameTooltip and GameTooltip:IsShown() and
            GameTooltipTextLeft1 then
        hoveredWorldName = safe(GameTooltipTextLeft1:GetText(), 75)
        if UnitExists('mouseover') and UnitIsDead('mouseover') then
            hoveredGuid = UnitGUID('mouseover') or ''
            hoveredDead = hoveredGuid ~= '' and '1' or '0'
        end
    end
    local targeting = SpellIsTargeting and SpellIsTargeting() and '1' or '0'
    appendLine(table.concat({'G', hoveredWorldName, targeting, hoveredGuid, hoveredDead}, '\t'))
    -- Prioritize explicitly requested spellbook probes ahead of optional
    -- quest detail, gear, and merchant records so a busy frame cannot
    -- silently drop the result. SD always acknowledges the request.
    if observedAbilityName ~= '' and GetTime() < observedAbilityUntil then
        local bookIndex, spellId, status, matches =
            resolveSpellbook(observedAbilityName)
        appendLine(table.concat({'SD', safe(observedAbilityName,48),
            status, tostring(matches)}, '\t'))
        if bookIndex > 0 then
            appendLine(table.concat({'SF', tostring(bookIndex),
                tostring(spellId), safe(observedAbilityName,48)}, '\t'))
        end
    end
    -- BEGIN ACTIONBAR OBSERVATIONS
    -- Main bar observations are *priority* telemetry. Publishing these
    -- before quest/gear/merchant rows prevents omitted AS/ES data from
    -- causing repeated placement. AB never authorizes an input: its last
    -- field says whether the slot's digit key was independently verified.
    -- The 1-0 keys operate on the CURRENT visible main bar page.
    -- The same physical keys can select a different set of underlying
    -- action indexes after changing page; never trust base indices alone.
    local page = GetActionBarPage and GetActionBarPage() or 0
    if type(page) ~= 'number' or page < 1 or page > 6 or
            page ~= math.floor(page) then page = 0 end
    local freeAction = 0
    appendLine('AH\t' .. (GetActionInfo and '1' or '0'))
    if GetActionInfo then
        for slot = 1, 10 do
            local actionIndex = page > 1 and ((page-1)*12+slot) or slot
            local keyOK = page > 0 and slotHasDigitBinding(slot)
            local kind, rawId = GetActionInfo(actionIndex)
            if not kind then
                if keyOK and freeAction == 0 then
                    freeAction = slot
                end
            elseif kind == 'spell' then
                local id, name = resolveActionSpell(actionIndex, rawId)
                if id and name then
                    appendLine(table.concat({'AB', tostring(slot),
                        tostring(id), safe(name,44),
                        keyOK and '1' or '0'}, '\t'))
                    if keyOK then
                        local usable = IsUsableAction and IsUsableAction(slot) and 1 or 0
                        local inRange = IsActionInRange and IsActionInRange(slot)
                        local range = inRange == nil and -1 or (inRange == 1 and 1 or 0)
                        local cooldown = 0
                        if GetActionCooldown then
                            local start, duration, enabled = GetActionCooldown(slot)
                            if enabled == 1 and type(start) == 'number' and
                                    type(duration) == 'number' then
                                cooldown = math.max(0, math.min(300000,
                                    math.floor(1000*(start+duration-GetTime()))))
                            end
                        end
                        appendLine(table.concat({'AS', tostring(slot),
                            tostring(id), safe(name,44), tostring(usable),
                            tostring(range), tostring(cooldown)}, '\t'))
                    end
                end
            end
        end
    end
    if freeAction > 0 then
        appendLine('ES\t' .. tostring(freeAction))
    end
    -- BEGIN RAW ACTIONBAR AUDIT
    -- Read-only raw actionbar inspection. WoW 3.3.5a can page the
    -- visible primary bar (12 buttons per page). GetActionInfo(7) may be
    -- different from the visible button 7 when another page is selected.
    -- These rows must NEVER authorize PlaceAction or a guessed key press.
    appendLine('APG\t' .. tostring(page))
    if GetActionInfo then
        for button = 1, 10 do
            for view = 1, (page > 1 and 2 or 1) do
                local index = view == 1 and button or ((page-1)*12+button)
                local kind, id = GetActionInfo(index)
                if (not kind or kind=='empty') and (not HasAction or not HasAction(index)) then kind,id='empty',0 end
                local name = ''
                if kind == 'spell' and type(id) == 'number' then
                    local _, resolvedName = resolveActionSpell(index, id)
                    name = resolvedName or ''
                elseif kind == 'macro' and GetActionText then
                    name = GetActionText(index) or ''
                end
                -- Emit empty positions too: an unreported slot must be
                -- distinguishable from a genuinely empty position.
                local row = table.concat({'AR', view == 1 and 'base' or 'visible',
                    tostring(button), tostring(index), safe(kind or 'empty',24),
                    type(id) == 'number' and tostring(math.floor(id)) or '0',
                    safe(name,44), slotHasDigitBinding(button) and '1' or '0'}, '\t')
                appendLine(row)
            end
        end
    end
    -- END RAW ACTIONBAR AUDIT
    -- BEGIN ACTION IDENTITY TELEMETRY
    -- AX is purely diagnostic. Keep AS / legacy F unchanged until the
    -- user confirms which interpretation actually matches visible spells.
    if GetActionInfo then
        for button = 1, 10 do
            local index = page > 1 and (page-1)*12+button or button
            local kind, rawId = GetActionInfo(index)
            if kind == 'spell' and type(rawId) == 'number' and
                    rawId > 0 and rawId < 2147483648 then
                local dbName, bookName, bookId, dbIconOK, bookIconOK =
                    auditActionIdentity(index, rawId)
                appendLine(table.concat({'AX', tostring(button),
                    tostring(index), tostring(rawId),
                    safe(dbName,44), safe(bookName,44),
                    tostring(bookId), dbIconOK, bookIconOK}, '\t'))
            end
        end
    end
    -- END ACTION IDENTITY TELEMETRY
    -- END ACTIONBAR OBSERVATIONS
    if barEditEnabled and page==1 then
        for button=1,10 do
            local kind,id,name=visibleBarIdentity(button)
            if kind then
                appendLine(table.concat({'HV',tostring(button),kind,tostring(id),safe(name,44)}, '\t'))
            end
        end
    end
    -- Inventory tracking is read only. Match ItemId exactly against source
    -- Horde XML and report current inventory count in each fresh frame.
    if trackedQuestItemId > 0 and GetItemCount then
        local counted = GetItemCount(trackedQuestItemId, false)
        if type(counted) == 'number' and counted >= 0 and
                counted == math.floor(counted) and counted <= 200000 then
            -- GetItemInfo may initially return nil until the client caches
            -- the item. Keep reporting the ID and quantity, but never
            -- invent a journal item name when the lookup is unavailable.
            local itemName = GetItemInfo and GetItemInfo(trackedQuestItemId)
            appendLine(table.concat({'J', tostring(trackedQuestItemId),
                tostring(counted), safe(itemName, 65)}, '\t'))
        end
    end
    -- Optional status extension: no new protocol version is required. If the
    -- status line cannot fit, the existing truncation marker prevents guessing.
    local mana = UnitMana('player') or 0
    local maxmana = UnitManaMax('player') or 0
    local free, capacity = 0, 0
    for bag = 0, 4 do
        local slots = GetContainerNumSlots(bag) or 0
        capacity = capacity + slots
        for slot = 1, slots do
            local texture = GetContainerItemInfo(bag, slot)
            if not texture then free = free + 1 end
        end
    end
    -- Some WotLK builds may not expose durability on all equip slots.
    -- Report -1 when unavailable instead of assuming equipment is healthy.
    local durability = -1
    if GetInventoryItemDurability then
        for slot = 1, 19 do
            local now, maximum = GetInventoryItemDurability(slot)
            if now and maximum and maximum > 0 then
                local percent = math.floor(100 * now / maximum + 0.5)
                if durability < 0 or percent < durability then
                    durability = percent
                end
            end
        end
    end
    local talents = -1
    if UnitCharacterPoints then
        talents = UnitCharacterPoints('player') or -1
    end
    local _, classToken = UnitClass('player')
    local _, raceToken = UnitRace('player')
    appendLine(table.concat({'S', tostring(mana), tostring(maxmana),
        tostring(free), tostring(capacity), tostring(durability),
        tostring(talents), tostring(GetMoney() or 0),
        safe(classToken, 18), safe(raceToken, 18)}, '\t'))
    -- Combat observation. Creature entry is encoded in the 3.3.5a UnitGUID
    -- as 0xF130 + six hex digits for entry + six for spawn ID. Never infer it
    -- from localized NPC names or the currently selected target label.
    local targetGuid = UnitExists('target') and UnitGUID('target') or ''
    local targetEntry = 0
    if type(targetGuid) == 'string' and string.match(targetGuid, '^0x[Ff]130%x%x%x%x%x%x%x%x%x%x%x%x$') then
        targetEntry = tonumber(string.sub(targetGuid, 7, 12), 16) or 0
    end
    local targetHealth = UnitExists('target') and (UnitHealth('target') or 0) or 0
    local targetMax = UnitExists('target') and (UnitHealthMax('target') or 0) or 0
    local targetDead = UnitExists('target') and UnitIsDead('target') and 1 or 0
    local canAttack = UnitExists('target') and UnitCanAttack('player', 'target') and 1 or 0
    local targetRange = -1
    if UnitExists('target') and IsSpellInRange then
        local ok, value = pcall(IsSpellInRange, 'Fireball', 'target')
        if ok and value ~= nil then targetRange = value == 1 and 1 or 0 end
    end
    -- A hostile target is authorized for *defensive* combat only when
    -- target-of-target resolves to this exact player GUID, not merely because
    -- it is an attackable unit near the travel path.
    local attackingPlayer = '-1'
    if UnitExists('target') and UnitExists('targettarget') then
        attackingPlayer = UnitGUID('targettarget') == guid and '1' or '0'
    end
    -- Reaction 1..3 is an actively hostile (red) NPC faction; reaction 4
    -- is neutral (yellow) and must not be preemptively attacked.
    local reaction = UnitExists('target') and UnitReaction and
        UnitReaction('target', 'player') or nil
    if type(reaction) ~= 'number' or reaction < 1 or reaction > 8 then
        reaction = 0
    end
    appendLine(table.concat({'T', tostring(targetEntry), tostring(targetHealth),
        tostring(targetMax), tostring(targetDead), tostring(canAttack),
        tostring(targetRange), attackingPlayer, tostring(reaction),
        tostring(UnitExists('target') and UnitLevel('target') or 0),
        tostring(UnitExists('target') and UnitClassification('target') or ''),
        safe(UnitExists('target') and UnitCreatureType and UnitCreatureType('target') or '', 32)}, '\t'))
    local function known(spellId)
        if not IsSpellKnown then return -1 end
        local ok, value = pcall(IsSpellKnown, spellId)
        if not ok or value == nil then return -1 end
        return value and 1 or 0
    end
    local arcane = 0
    local armor = 0
    for i = 1, 40 do
        local name = UnitBuff('player', i)
        if not name then break end
        if name == 'Arcane Intellect' then arcane = 1 end
        if name == 'Frost Armor' or name == 'Ice Armor' or name == 'Mage Armor' then armor = 1 end
    end
    appendLine(table.concat({'B', tostring(known(1459)), tostring(arcane),
        tostring(known(168)), tostring(armor), tostring(known(133))}, '\t'))

    -- Read-only Mage sustenance telemetry: exact known conjured item IDs and
    -- verified bag/slot for the best available stack. The addon NEVER casts
    -- conjuration or uses food; the armed external controller decides.
    local conjuredFood = {5349, 1113, 1114, 1487, 8075, 8076, 22895, 22019}
    local conjuredWater = {5350, 2288, 2136, 3772, 8077, 8078, 8079, 30703, 22018}
    local function scanConjured(ids)
        local rankById = {}
        for rank, id in ipairs(ids) do rankById[id] = rank end
        local total, bestRank, bestBag, bestSlot, bestItem = 0, 0, -1, 0, 0
        for bag = 0, 4 do
            local slots = GetContainerNumSlots(bag) or 0
            for slot = 1, slots do
                local link = GetContainerItemLink(bag, slot)
                local id = link and tonumber(string.match(link, 'item:(%d+)'))
                local rank = id and rankById[id] or nil
                if rank then
                    local _, qty, locked = GetContainerItemInfo(bag, slot)
                    if type(qty) == 'number' and qty > 0 and not locked then
                        total = total + qty
                        if rank > bestRank then
                            bestRank, bestBag, bestSlot, bestItem = rank, bag, slot, id
                        end
                    end
                end
            end
        end
        return math.min(5000, total), bestBag, bestSlot, bestItem
    end
    local foodCount, foodBag, foodSlot, foodItem = scanConjured(conjuredFood)
    local waterCount, waterBag, waterSlot, waterItem = scanConjured(conjuredWater)
    -- Known instant healing potions only; observe, never use from Lua.
    local healingRanks = {[118]=1,[858]=2,[929]=3,[1710]=4,[3928]=5,
        [13446]=6,[22829]=7,[33447]=8}
    local potionBag,potionSlot,potionID,potionQty,potionRank = -1,0,0,0,0
    if GetContainerItemCooldown and GetContainerItemQuestInfo and GetItemInfo then
        for bag=0,4 do
            for slot=1,(GetContainerNumSlots(bag) or 0) do
                local link=GetContainerItemLink(bag,slot)
                local id=link and tonumber(string.match(link,'item:(%d+)'))
                local rank=id and healingRanks[id]
                if rank and rank>potionRank then
                    local _,qty,locked=GetContainerItemInfo(bag,slot)
                    local _,_,_,_,required=GetItemInfo(link)
                    local start,duration,enabled=GetContainerItemCooldown(bag,slot)
                    if qty and qty>0 and not locked and required and
                        required<=UnitLevel('player') and enabled==1 and
                        start and duration and (duration==0 or start+duration<=GetTime()) and
                        not GetContainerItemQuestInfo(bag,slot) then
                        potionBag,potionSlot,potionID,potionQty,potionRank=bag,slot,id,qty,rank
                    end
                end
            end
        end
    end
    -- First aid supplies: known bandage items (observe the best stack) and
    -- total linen cloth held. Crafting and use decisions live in Python.
    local clothIds = {[2589]=1,[2592]=2,[4306]=3,[4338]=4,[14047]=5,[21877]=6,[33470]=7}
    local clothTotals,bandageTotals = {0,0,0,0,0,0,0}, {0,0,0,0,0,0,0,0,0,0,0,0,0,0}
    local owner = UnitGUID('player')
    if owner ~= firstAidOwner then firstAidRank,firstAidOwner = -1,owner end
    local aidOpen = firstAidVisible() and 1 or 0
    if aidOpen==1 then
        local observed = firstAidRecipes()
        firstAidRank=observed
    end
    local learned = firstAidRank
    local skill,skillCap = 0,0
    if GetNumSkillLines and GetSkillLineInfo then
        for i=1,GetNumSkillLines() do
            local name,header,_,value,_,_,cap = GetSkillLineInfo(i)
            if not header and name=='First Aid' then
                skill,skillCap=tonumber(value) or 0,tonumber(cap) or 0
                break
            end
        end
    end
    local bandageBag,bandageSlot,bandageID,bandageQty,bandageRank = -1,0,0,0,0
    local clothCount = 0
    for bag=0,4 do
        for slot=1,(GetContainerNumSlots(bag) or 0) do
            local link=GetContainerItemLink(bag,slot)
            local id=link and tonumber(string.match(link,'item:(%d+)'))
            if id and clothIds[id] then
                local _,qty,locked=GetContainerItemInfo(bag,slot)
                if type(qty)=='number' and qty>0 and not locked then
                    clothTotals[clothIds[id]]=clothTotals[clothIds[id]]+qty
                    if id==2589 then clothCount=clothCount+qty end
                end
            end
            local rank=id and bandageRanks[id]
            if rank then
                local _,qty,locked=GetContainerItemInfo(bag,slot)
                if type(qty)=='number' and qty>0 and not locked then
                    bandageTotals[rank]=bandageTotals[rank]+qty
                    if rank>bandageRank or (rank==bandageRank and qty>bandageQty) then
                        bandageBag,bandageSlot,bandageID,bandageQty,bandageRank =
                            bag,slot,id,qty,rank
                    end
                end
            end
        end
    end
    clothCount = math.min(5000, clothCount)
    if bandageQty == 0 then bandageBag,bandageSlot,bandageID = -1,0,0 end
    appendLine(table.concat({'X', tostring(known(587)), tostring(known(5504)),
        tostring(foodCount), tostring(waterCount),
        tostring(foodBag), tostring(foodSlot), tostring(foodItem),
        tostring(waterBag), tostring(waterSlot), tostring(waterItem),
        tostring(potionBag), tostring(potionSlot), tostring(potionID), tostring(potionQty),
        tostring(bandageBag), tostring(bandageSlot), tostring(bandageID),
        tostring(bandageQty), tostring(clothCount), tostring(learned),
        tostring(skill), tostring(skillCap), table.concat(clothTotals,'\t'),
        table.concat(bandageTotals,'\t'), tostring(aidOpen)}, '\t'))
    -- BEGIN HEARTHSTONE TELEMETRY
    do
    -- Bind map and remaining stone cooldown, from the server's own state.
    -- Hearthstone is not an equippable bag; observe its exact slot separately.
    -- The ride is verified through position telemetry, never through this row.
    local hearthMap,hearthCd,bindName = -1,-1,''
    if GetBindLocation then
        -- WotLK 3.3.5's native hearth API: GetBindLocation() returns the
        -- bound subzone name (e.g. 'Brill'). GetHearthstoneInfo is a 4.x+
        -- API and GetHomeContinent/GetHomeZone are Vanilla/TBC-era: this
        -- client has neither, so both guards below were always false and
        -- the bot could not observe a bind that had actually succeeded
        -- (runs 20261129-074831 and 20261129-162321). Python resolves the
        -- map from this town name; the row stays tab-separated.
        local ok,name = pcall(GetBindLocation)
        if ok and type(name) == 'string' and name ~= '' and name ~= HOME_INN then
            bindName = name
        end
    elseif GetHearthstoneInfo then
        -- Unbound returns nil or a 0,0 point; a real bind never sits at 0,0.
        -- Map id 0 (Eastern Kingdoms) is valid, so the point decides bound.
        local ok,m,x,y = pcall(GetHearthstoneInfo)
        if ok and m and x and y and x > 0 and y > 0 and m >= 0 then
            hearthMap = m
        end
    elseif GetHomeContinent and GetHomeZone then
        -- 3.3.5 clients have no GetHearthstoneInfo (retail-era API; run
        -- 20261129-074831 proved the guard above never fired on this
        -- client). The home bind is GetHomeContinent()+GetHomeZone(),
        -- removed in 4.x: zone 0/nil means unbound, continent is the map.
        local okC,c = pcall(GetHomeContinent)
        local okZ,z = pcall(GetHomeZone)
        if okC and c and c >= 0 and okZ and z and z > 0 then
            hearthMap = c
        end
    end
    if GetItemCooldown then
        local start,duration = GetItemCooldown(6948)
        if start and duration and duration>0 and start+duration>GetTime() then
            hearthCd=math.ceil(start+duration-GetTime())
        else
            hearthCd=0
        end
    end
    local stoneBag,stoneSlot = -1,0
    if GetContainerItemLink then
        for bag=0,4 do
            for slot=1,(GetContainerNumSlots(bag) or 0) do
                local link=GetContainerItemLink(bag,slot)
                if link and tonumber(string.match(link,'item:(%d+)'))==6948 then
                    local _,_,locked=GetContainerItemInfo(bag,slot)
                    if not locked then stoneBag,stoneSlot=bag,slot end
                end
            end
        end
    end
    appendLine(table.concat({'HS', tostring(hearthMap),
        tostring(hearthCd), safe(bindName, 64),stoneBag,stoneSlot}, '\t'))
    end
    -- END HEARTHSTONE TELEMETRY
    -- Fast, observable Fireball input. Never guess an action-bar slot:
    -- export a digit key ONLY when its bound button actually holds the
    -- Fireball spell (not a macro or unrelated action). Cast timing is
    -- measured from UnitCastingInfo, not projectile impact guesses.
    local fireballKey = '-'
    local fireballName = GetSpellInfo and GetSpellInfo(133)
    if fireballName and GetActionInfo and page > 0 then
        for button = 1, 10 do
            local actionIndex = page > 1 and ((page-1)*12+button) or button
            local kind, rawId = GetActionInfo(actionIndex)
            if kind == 'spell' and slotHasDigitBinding(button) then
                local spellId, name = resolveActionSpell(actionIndex, rawId)
                if spellId and spellId > 0 and name == fireballName then
                    fireballKey = button == 10 and '0' or tostring(button)
                    break
                end
            end
        end
    end
    local remaining = -1
    if UnitCastingInfo then
        local castName, _, _, _, startTime, endTime =
            UnitCastingInfo('player')
        if castName == fireballName and type(endTime) == 'number' then
            remaining = math.max(0, math.min(20000,
                math.floor(endTime - GetTime() * 1000)))
        end
    end
    appendLine(table.concat({'F', fireballKey, tostring(remaining)}, '\t'))
    local lootCount = 0
    if LootFrame and LootFrame:IsShown() and GetNumLootItems then
        lootCount = math.min(GetNumLootItems() or 0, 16)
    end
    appendLine(table.concat({'L', tostring(lootCount),
        (LootFrame and LootFrame:IsShown()) and '1' or '0'}, '\t'))
    -- Read-only NPC dialogue state. GetQuestID() reads the open quest frame,
    -- not the quest log; 0 means the client did not expose a quest ID.
    local dialog = 'none'
    if QuestFrame and QuestFrame:IsShown() then
        if QuestFrameDetailPanel and QuestFrameDetailPanel:IsShown() then
            dialog = 'detail'
        elseif QuestFrameProgressPanel and QuestFrameProgressPanel:IsShown() then
            dialog = 'progress'
        elseif QuestFrameRewardPanel and QuestFrameRewardPanel:IsShown() then
            dialog = 'reward'
        elseif QuestFrameGreetingPanel and QuestFrameGreetingPanel:IsShown() then
            dialog = 'greeting'
        end
    elseif GossipFrame and GossipFrame:IsShown() then
        dialog = 'gossip'
    end
    local dialogQuestID = 0
    if (dialog == 'detail' or dialog == 'progress' or dialog == 'reward') and GetQuestID then
        dialogQuestID = tonumber(GetQuestID()) or 0
    end
    -- On some WotLK 3.3.5 clients GetQuestID() returns 0 while the quest
    -- detail frame is visible. GetTitleText() is supplied by the original
    -- QuestFrame UI and identifies the displayed quest by its visible title.
    -- Only include the title when a quest panel is actually visible; never
    -- reuse stale text outside a quest frame.
    local dialogQuestTitle = ''
    if (dialog == 'detail' or dialog == 'progress' or dialog == 'reward') and GetTitleText then
        dialogQuestTitle = safe(GetTitleText(), 100)
    end
    -- Use the *currently shown* quest panel's text only if the client API
    -- does not supply a title. Do not reuse stale text from an invisible panel.
    if dialogQuestTitle == '' and dialog == 'progress' and QuestProgressTitleText
            and QuestProgressTitleText:IsShown() then
        dialogQuestTitle = safe(QuestProgressTitleText:GetText(), 100)
    elseif dialogQuestTitle == '' and (dialog == 'detail' or dialog == 'reward')
            and QuestInfoTitleHeader and QuestInfoTitleHeader:IsShown() then
        dialogQuestTitle = safe(QuestInfoTitleHeader:GetText(), 100)
    end
    local rewardChoices, moneyRequired = -1, -1
    if dialog == 'reward' then
        if GetNumQuestChoices then rewardChoices = GetNumQuestChoices() or -1 end
        if GetQuestMoneyToGet then moneyRequired = GetQuestMoneyToGet() or 0 end
    end
    appendLine(table.concat({'I', dialog, tostring(dialogQuestID), dialogQuestTitle,
        tostring(rewardChoices), tostring(moneyRequired)}, '\t'))
    -- Gossip service options are distinct from available/active quest titles.
    -- 3.3.5a GetGossipOptions returns alternating (text, type) values.
    -- Export a COMPLETE numbered list only if it fits; Python must not
    -- guess that the first option is always training or merchant service.
    if dialog == 'gossip' and GetNumGossipOptions and GetGossipOptions then
        local count = GetNumGossipOptions() or 0
        if count >= 0 and count <= 32 then
            local pairValues = {GetGossipOptions()}
            local rows = {}
            local valid = true
            for i = 1, count do
                local name = pairValues[2*i - 1]
                local kind = pairValues[2*i]
                if type(name) ~= 'string' or name == '' or
                        type(kind) ~= 'string' or kind == '' then
                    valid = false
                    break
                end
                table.insert(rows, table.concat({'H', tostring(i),
                    safe(kind, 24), safe(name, 90)}, '\t'))
            end
            local needed = 7
            for _, row in ipairs(rows) do
                needed = needed + string.len(row) + 1
            end
            if valid and payloadBytes + needed <= CAPACITY - 20 then
                appendLine(table.concat({'K', tostring(count)}, '\t'))
                for _, row in ipairs(rows) do appendLine(row) end
            end
        end
    end
    -- Read actual reward options from the visible quest panel, rather than
    -- assuming quest IDs have the same items/order on every server. GetItemInfo
    -- may be uncached: report an unknown slot/level and let Python fail closed.
    if dialog == 'reward' and rewardChoices and rewardChoices > 0 and
            rewardChoices <= 12 and GetQuestItemInfo then
        for i = 1, rewardChoices do
            local ok, name, texture, quantity, quality, usable = pcall(GetQuestItemInfo, 'choice', i)
            if not ok then name, usable, quantity = nil, nil, nil end
            local link = GetQuestItemLink and GetQuestItemLink('choice', i) or nil
            local itemId = link and tonumber(string.match(link, 'item:(%d+)')) or 0
            local itemLevel, equipSlot, vendorPrice = -1, '', -1
            if link and GetItemInfo then
                local cached, _, _, _, level, _, _, _, _, slot, _, price =
                    pcall(GetItemInfo, link)
                if cached then
                    itemLevel = tonumber(level) or -1
                    equipSlot = safe(slot, 32)
                    vendorPrice = tonumber(price) or -1
                end
            end
            local usableFlag = usable == nil and '-1' or (usable and '1' or '0')
            if not appendLine(table.concat({'R', tostring(i), safe(name, 80),
                usableFlag, equipSlot, tostring(itemLevel), tostring(itemId),
                tostring(vendorPrice), tostring(math.max(1, tonumber(quantity) or 1))}, '\t')) then
                break
            end
        end
    end
    -- Find the exact on-screen button associated with each *active* quest.
    -- GossipTitleButtonN's frame N is NOT the same as its GetID(): available
    -- quests appear first, so a quest with active index 1 may be button 3.
    -- The frame is the one a human actually clicks. 0 = no unique visible match.
    local function activeButton(source, questIndex)
        local number = 0
        for i = 1, 32 do
            local button = _G[(source == 'gossip' and 'GossipTitleButton' or 'QuestTitleButton') .. i]
            if button and button:IsShown() and button:GetID() == questIndex and
                    ((source == 'gossip' and button.type == 'Active') or
                     (source == 'greeting' and button.isActive == 1)) then
                if number ~= 0 then return 0 end
                number = i
            end
        end
        return number
    end
    -- Active quest-list entries are different from the quest progress/reward
    -- panel. The 3.3.5a GossipFrame API returns four fields per active quest:
    -- title, level, isLowLevel, isComplete. QuestFrameGreetingPanel uses
    -- GetActiveTitle(i) -> title, isComplete. Report only active quest entries;
    -- never choose a quest from the available/new quest list by accident.
    if dialog == 'gossip' and GetNumGossipActiveQuests and GetGossipActiveQuests then
        local count = math.min(GetNumGossipActiveQuests() or 0, 32)
        local options = {GetGossipActiveQuests()}
        for i = 1, count do
            local title = options[(i - 1) * 4 + 1]
            local isComplete = options[(i - 1) * 4 + 4]
            if title then
                appendLine(table.concat({'A', 'gossip', tostring(i),
                    isComplete and '1' or '0', safe(title, 100),
                    tostring(activeButton('gossip', i))}, '\t'))
            end
        end
    elseif dialog == 'greeting' and GetNumActiveQuests and GetActiveTitle then
        local count = math.min(GetNumActiveQuests() or 0, 32)
        for i = 1, count do
            local title, isComplete = GetActiveTitle(i)
            if title then
                appendLine(table.concat({'A', 'greeting', tostring(i),
                    isComplete and '1' or '0', safe(title, 100),
                    tostring(activeButton('greeting', i))}, '\t'))
            end
        end
    end
    -- Available quests are separate from active turn-ins, and may share
    -- the same NPC. The actual on-screen button ID avoids indexing errors.
    local function availableButton(source, questIndex)
        local number = 0
        for n = 1, 32 do
            local button = _G[(source == 'gossip' and 'GossipTitleButton' or 'QuestTitleButton') .. n]
            if button and button:IsShown() and button:GetID() == questIndex and
                    ((source == 'gossip' and button.type == 'Available') or
                     (source == 'greeting' and button.isActive == 0)) then
                if number ~= 0 then return 0 end
                number = n
            end
        end
        return number
    end
    if dialog == 'gossip' and GetNumGossipAvailableQuests and GetGossipAvailableQuests then
        local count = math.min(GetNumGossipAvailableQuests() or 0, 32)
        local options = {GetGossipAvailableQuests()}
        for i = 1, count do
            local title = options[(i - 1) * 5 + 1]
            if title then
                appendLine(table.concat({'V', 'gossip', tostring(i), safe(title, 100),
                    tostring(availableButton('gossip', i))}, '\t'))
            end
        end
    elseif dialog == 'greeting' and GetNumAvailableQuests and GetAvailableTitle then
        local count = math.min(GetNumAvailableQuests() or 0, 32)
        for i = 1, count do
            local title = GetAvailableTitle(i)
            if title then
                appendLine(table.concat({'V', 'greeting', tostring(i), safe(title, 100),
                    tostring(availableButton('greeting', i))}, '\t'))
            end
        end
    end
    -- Publish the complete current journal before historical completion flags.
    local entries = GetNumQuestLogEntries() or 0
    for i = 1, entries do
        local title, level, _, _, isHeader, _, isComplete, _, questID = GetQuestLogTitle(i)
        if not isHeader and questID and questID > 0 then
            recentlyObservedQuestIds[questID] = true
            local qid = tostring(questID)
            local complete = (isComplete == 1) and '1' or '0'
            if not appendLine(table.concat({'Q', qid, tostring(level or 0), complete,
                safe(title, 70)}, '\t')) then break end
            local objectiveCount = GetNumQuestLeaderBoards(i) or 0
            for j = 1, objectiveCount do
                local description, kind, finished = GetQuestLogLeaderBoard(j, i)
                if not appendLine(table.concat({'O', qid, tostring(j),
                    finished and '1' or '0', safe(kind, 20), safe(description, 90)}, '\t')) then
                    break
                end
            end
        end
    end
    -- Distinguish an empty list from an incomplete/filtered trainer scan.
    -- N = class trainer frame; N2 = generic (profession) trainer frame.
    local trainerFrameKind = 0
    if ClassTrainerFrame and ClassTrainerFrame:IsShown() then trainerFrameKind = 1
    elseif TrainerFrame and TrainerFrame:IsShown() then trainerFrameKind = 2 end
    if trainerFrameKind > 0 and
            GetNumTrainerServices and GetTrainerServiceInfo then
        local services,audit = trainerServiceRows()
        local function header(count)
            return table.concat({trainerFrameKind==2 and 'N2' or 'N','1',
                tostring(count),unpack(audit)}, '\t')
        end
        local needed = string.len(header(#services))+1
        for _, row in ipairs(services) do needed = needed+string.len(row)+1 end
        if #services<=120 and payloadBytes+needed <= CAPACITY-20 then
            appendLine(header(#services))
            for _, row in ipairs(services) do appendLine(row) end
        else
            -- Keep window visibility and counts even when the rows don't fit.
            audit[9]=0
            appendLine(header(0))
        end
    end
    -- Completed quest history is intentionally profile-agnostic: emit observed
    -- server flags and recent journal IDs, not hard-coded quest 363.
    local completionStates = {}
    if completionCache then
        for id, done in pairs(completionCache) do
            if type(id) == 'number' and id > 0 and (done == true or done == 1) then
                completionStates[id] = 1
            end
        end
    end
    if IsQuestFlaggedCompleted then
        for id in pairs(recentlyObservedQuestIds) do
            local ok, done = pcall(IsQuestFlaggedCompleted, id)
            if ok and done ~= nil then
                if done == true or done == 1 then completionStates[id] = 1
                elseif completionStates[id] ~= 1 then completionStates[id] = 0 end
            end
        end
    end
    local completedIds = {}
    for id in pairs(completionStates) do table.insert(completedIds, id) end
    table.sort(completedIds)
    -- Bound the historical flag block. At early levels all history fits; on
    -- longer characters we prioritize recently seen quests first.
    local emitted = {}
    local recentIds = {}
    for id in pairs(recentlyObservedQuestIds) do table.insert(recentIds,id) end
    table.sort(recentIds)
    local count = 0
    for _, id in ipairs(recentIds) do
        if completionStates[id] ~= nil and count < 100 then
            appendLine(table.concat({'C', tostring(id), tostring(completionStates[id])}, '\t'))
            emitted[id] = true
            count = count + 1
        end
    end
    for _, id in ipairs(completedIds) do
        if not emitted[id] and count < 100 then
            local row = table.concat({'C', tostring(id), tostring(completionStates[id])}, '\t')
            if payloadBytes + string.len(row) + 1 > CAPACITY - 20 then break end
            appendLine(row)
            count = count + 1
        end
    end
    -- Optional bounded inventory scan for Mage cloth and main-hand upgrades. No equipment
    -- changes are made by this addon. Do not truncate core quest telemetry when
    -- the inventory has too many records: Z=0 disables automatic gear actions.
    local armorSlots = {
        INVTYPE_HEAD=1, INVTYPE_SHOULDER=3, INVTYPE_CHEST=5,
        INVTYPE_ROBE=5, INVTYPE_WAIST=6, INVTYPE_LEGS=7,
        INVTYPE_FEET=8, INVTYPE_WRIST=9, INVTYPE_HAND=10,
        INVTYPE_CLOAK=15
    }
    local mainLink = GetInventoryItemLink and GetInventoryItemLink('player',16)
    local offLink = GetInventoryItemLink and GetInventoryItemLink('player',17)
    local mainSubtype = nil
    if mainLink then
        local _,_,_,_,_,_,sub = GetItemInfo(mainLink)
        mainSubtype = sub
    end
    local weaponSkills = {Staves='Staves', Daggers='Daggers', Swords='Swords', ['One-Handed Swords']='Swords'}
    local function hasWeaponSkill(subtype)
        if mainSubtype == subtype then return true end
        local wanted = weaponSkills[subtype]
        if not wanted then return false end
        if GetNumSkillLines and GetSkillLineInfo then
            for i=1,GetNumSkillLines() do
                local name,header,_,rank = GetSkillLineInfo(i)
                if not header and name==wanted and (tonumber(rank) or 0)>0 then return true end
            end
        end
        local index = resolveSpellbook(wanted)
        return index and index>0
    end
    local function armorInfo(link)
        if not link or not GetItemInfo then return nil, false end
        local name, _, _, level, req, category, subtype, _, equip =
            GetItemInfo(link)
        if not name then return nil, true end
        local weapon = category=='Weapon' and weaponSkills[subtype] and
            (equip=='INVTYPE_WEAPON' or equip=='INVTYPE_WEAPONMAINHAND' or equip=='INVTYPE_2HWEAPON')
        if not weapon and (category ~= 'Armor' or subtype ~= 'Cloth' or not armorSlots[equip]) then
            return nil, false
        end
        local id = tonumber(string.match(link, 'item:(%d+)')) or 0
        if id < 1 then return nil, true end
        local stats = GetItemStats and GetItemStats(link) or {}
        if type(stats) ~= 'table' then stats = {} end
        -- Weight Mage primary attributes. Item level is only a tie-breaker.
        local score = math.floor(
            20*(stats.ITEM_MOD_SPELL_POWER_SHORT or 0) +
            10*(stats.ITEM_MOD_INTELLECT_SHORT or 0) +
            5*(stats.ITEM_MOD_SPIRIT_SHORT or 0) +
            3*(stats.ITEM_MOD_STAMINA_SHORT or 0) +
            6*(stats.ITEM_MOD_SPELL_HASTE_RATING_SHORT or 0) +
            6*(stats.ITEM_MOD_SPELL_CRIT_RATING_SHORT or 0) + 0.5)
        -- Human-readable caster stat list for the Python side to narrate
        -- the worn-vs-found comparison; only non-zero scored stats.
        local shown = {}
        local function pushStat(token, value)
            value = tonumber(value) or 0
            if value ~= 0 then table.insert(shown, token .. tostring(value)) end
        end
        pushStat('SPD', stats.ITEM_MOD_SPELL_POWER_SHORT)
        pushStat('INT', stats.ITEM_MOD_INTELLECT_SHORT)
        pushStat('SPI', stats.ITEM_MOD_SPIRIT_SHORT)
        pushStat('STA', stats.ITEM_MOD_STAMINA_SHORT)
        pushStat('HST', stats.ITEM_MOD_SPELL_HASTE_RATING_SHORT)
        pushStat('CRT', stats.ITEM_MOD_SPELL_CRIT_RATING_SHORT)
        local canEquip = IsEquippableItem and IsEquippableItem(link) and 1 or 0
        if weapon and (not hasWeaponSkill(subtype) or offLink) then canEquip=0 end
        return {id=id, name=safe(name, 55), ilvl=tonumber(level) or -1,
                req=tonumber(req) or -1, inv=weapon and 16 or armorSlots[equip],
                score=score, allowed=canEquip,
                statstr=safe(table.concat(shown, ','), 96)}, false
    end
    local rows = {}
    local gearComplete = 1
    for slot = 1, 19 do
        local link = GetInventoryItemLink and GetInventoryItemLink('player', slot)
        if link then
            local gear, unknown = armorInfo(link)
            if unknown then gearComplete = 0 end
            if gear and gear.inv == slot then
                table.insert(rows, table.concat({'W', tostring(slot),
                    tostring(gear.id), tostring(gear.ilvl),
                    tostring(gear.score), gear.name, gear.statstr}, '\t'))
            end
        end
    end
    local found = 0
    for bag = 0, 4 do
        for slot = 1, GetContainerNumSlots(bag) or 0 do
            local link = GetContainerItemLink(bag, slot)
            if link then
                local item, unknown = armorInfo(link)
                if unknown then gearComplete = 0 end
                if item then
                    found = found + 1
                    if found <= 20 then
                        table.insert(rows, table.concat({'U', tostring(bag),
                            tostring(slot), tostring(item.id), tostring(item.inv),
                            tostring(item.ilvl), tostring(item.req),
                            tostring(item.score), tostring(item.allowed),
                            item.name, item.statstr}, '\t'))
                    else
                        gearComplete = 0
                    end
                end
            end
        end
    end
    local mainGear = mainLink and armorInfo(mainLink) or nil
    local weaponSafe = not offLink and (not mainLink or (mainGear and mainGear.inv==16))
    -- Report only an unambiguous enabled equipment-binding confirmation.
    -- -1 means a visible dialog that cannot be safely attributed to equip.
    local bindPopup = 0
    for i = 1, (STATICPOPUP_NUMDIALOGS or 4) do
        local popup = _G['StaticPopup' .. i]
        local button = _G['StaticPopup' .. i .. 'Button1']
        if popup and popup:IsShown() then
            if bindPopup == 0 and i <= 4 and button and button:IsEnabled() and
                    (popup.which == 'EQUIP_BIND' or popup.which == 'AUTOEQUIP_BIND') then
                bindPopup = i
            else
                bindPopup = -1
            end
        end
    end
    local bytes = 16
    for _, row in ipairs(rows) do bytes = bytes + string.len(row) + 1 end
    if gearComplete == 1 and payloadBytes + bytes <= CAPACITY - 20 then
        for _, row in ipairs(rows) do appendLine(row) end
        appendLine('Z\t1')
        appendLine('WG\t' .. (weaponSafe and '1' or '0') .. '\t' .. tostring(bindPopup))
    elseif payloadBytes + 4 <= CAPACITY - 20 then
        appendLine('Z\t0')
    end
    -- Compact, optional bag capacity snapshot. Never guess bag size from
    -- GetItemInfo's stack limit, and never treat specialty bags as upgrades.
    if not (MerchantFrame and MerchantFrame:IsShown()) and
            GetItemFamily and GetCursorInfo and not GetCursorInfo() and
            GetContainerItemLink and GetInventoryItemLink and GetItemInfo then
        local bagRows,candidates={},{}
        local complete=true
        for bag=1,4 do
            local link=GetInventoryItemLink('player',19+bag)
            local id=link and tonumber(string.match(link,'item:(%d+)')) or 0
            local size=GetContainerNumSlots(bag) or 0
            local family=0
            if link then family=GetItemFamily(link) end
            if (id==0)~=(size==0) or family==nil then complete=false end
            table.insert(bagRows,table.concat({'BE',bag,id,size,family or 0},'\t'))
        end
        for bag=0,4 do
            for slot=1,(GetContainerNumSlots(bag) or 0) do
                local link=GetContainerItemLink(bag,slot)
                if link then
                    local name,_,_,_,required,_,_,_,equipLoc=GetItemInfo(link)
                    local _,_,locked=GetContainerItemInfo(bag,slot)
                    if not name or not equipLoc then
                        complete=false
                    elseif equipLoc=='INVTYPE_BAG' and GetItemFamily(link)==0 and
                            not locked and (required or 0)<=UnitLevel('player') then
                        local id=tonumber(string.match(link,'item:(%d+)'))
                        local size=observedBagSize(link)
                        if id and size then
                            table.insert(candidates,table.concat({'BC',bag,slot,id,size},'\t'))
                        else
                            complete=false
                        end
                    end
                end
            end
        end
        local needed=12
        for _,row in ipairs(bagRows) do needed=needed+string.len(row)+1 end
        for _,row in ipairs(candidates) do needed=needed+string.len(row)+1 end
        if complete and #candidates<=64 and payloadBytes+needed<=CAPACITY-20 then
            appendLine('BG\t'..#candidates)
            for _,row in ipairs(bagRows) do appendLine(row) end
            for _,row in ipairs(candidates) do appendLine(row) end
        end
    end
    -- Merchant sales candidates are read only. Never emit bags, active quest
    -- items, soulbound equipment on the character, or item classes unknown to
    -- this 3.3.5 client. Never call UseContainerItem inside the addon.
    -- The Python controller verifies full frames twice, then right-clicks
    -- only one selected, verified slot and checks sale results.
    -- Quest starters may not have the active quest-item flag.
    if GetContainerItemQuestInfo and GetContainerItemLink then
        for bag=0,4 do
            for slot=1,(GetContainerNumSlots(bag) or 0) do
                local link=GetContainerItemLink(bag,slot)
                local id=link and tonumber(string.match(link,'item:(%d+)'))
                if id then
                    local _,questID,active=GetContainerItemQuestInfo(bag,slot)
                    if tonumber(questID) and tonumber(questID)>0 then
                        local _,_,locked=GetContainerItemInfo(bag,slot)
                        local row=table.concat({'IQ',bag,slot,id,questID,
                            active and 1 or 0,locked and 1 or 0},'\t')
                        if payloadBytes+string.len(row)+1<=CAPACITY-20 then
                            appendLine(row)
                        end
                    end
                end
            end
        end
    end
    -- BEGIN MERCHANT CANDIDATE BATCH
    do
        local merchantVisible = MerchantFrame and MerchantFrame:IsShown()
        local rows = {}
        -- The buyback tab can ignore right-click sales; require the normal
        -- merchant sell tab and a quest-item API before authorizing sales.
        local saleScanComplete = (
            GetContainerItemQuestInfo and
            (not merchantVisible or not MerchantFrame.selectedTab or MerchantFrame.selectedTab == 1)
            ) and 1 or 0
        local equipTypes = {
            INVTYPE_HEAD=1, INVTYPE_NECK=1, INVTYPE_SHOULDER=1,
            INVTYPE_BODY=1, INVTYPE_CHEST=1, INVTYPE_ROBE=1,
            INVTYPE_WAIST=1, INVTYPE_LEGS=1, INVTYPE_FEET=1,
            INVTYPE_WRIST=1, INVTYPE_HAND=1, INVTYPE_FINGER=1,
            INVTYPE_TRINKET=1, INVTYPE_CLOAK=1,
            INVTYPE_WEAPON=1, INVTYPE_2HWEAPON=1,
            INVTYPE_WEAPONMAINHAND=1, INVTYPE_WEAPONOFFHAND=1,
            INVTYPE_SHIELD=1, INVTYPE_HOLDABLE=1, INVTYPE_RANGED=1,
            INVTYPE_RANGEDRIGHT=1, INVTYPE_THROWN=1, INVTYPE_RELIC=1
        }
        if saleScanComplete == 1 then
            for bag = 0, 4 do
                for slot = 1, (GetContainerNumSlots(bag) or 0) do
                    local link = GetContainerItemLink(bag, slot)
                    if link then
                        local _, qty, locked = GetContainerItemInfo(bag, slot)
                        local id = tonumber(string.match(link, 'item:(%d+)'))
                        local name, _, quality, _, _, itemType, subtype,
                            _, equipLoc, _, price = GetItemInfo(link)
                        local isQuest, startsQuest = GetContainerItemQuestInfo(bag, slot)
                        -- Uncached item metadata must not authorize a sale.
                        if not (id and qty and quality and price and itemType
                                and equipLoc and name) then
                            -- During a live sale, omit only this unresolved slot.
                            -- Outside the merchant, require a full inventory scan
                            -- for resale estimates and training decisions.
                            if not merchantVisible then saleScanComplete = 0 end
                        elseif (not isQuest and not (tonumber(startsQuest) and tonumber(startsQuest)>0) and itemType ~= ITEM_CLASS_QUEST and itemType~='Quest'
                                and itemType~='Container' and itemType~='Key' and id~=6948
                                -- Ordinary white food/drink may be sold too.
                                -- Python independently protects healing/mana potions.
                                and (itemType~='Consumable' or bandageRanks[id] or id==3434 or
                                     (quality==1 and subtype and subtype~='Bandage'))
                                and not locked and price > 0 and
                                -- Preserve Mage-compatible equipment we do not score yet.
                                not (equipLoc=='INVTYPE_HOLDABLE' or equipLoc=='INVTYPE_FINGER' or
                                     equipLoc=='INVTYPE_NECK' or equipLoc=='INVTYPE_TRINKET' or
                                     (itemType=='Weapon' and (subtype=='Wands' or
                                       (weaponSkills[subtype] and equipLoc=='INVTYPE_WEAPONOFFHAND')))) and
                                (quality == 0 or
                                 (quality <= 2 and equipTypes[equipLoc]) or
                                 (quality == 2 and itemType=='Recipe' and equipLoc=='') or
                                 (quality == 1 and equipLoc==''))) then
                            table.insert(rows, table.concat({
                                'D', tostring(bag), tostring(slot),
                                tostring(id), tostring(qty), tostring(quality),
                                tostring(price), '0', tostring(locked and 1 or 0),
                                safe((quality==2 and itemType=='Recipe' and equipLoc=='') and 'VENDOR_RECIPE' or
                                     ((quality==1 and equipLoc=='') and 'VENDOR_JUNK' or equipLoc), 27)}, '\t'))
                        end
                    end
                end
            end
        end
        -- A live merchant frame can publish a deterministic bounded batch.
        -- Every emitted row has complete metadata and has passed the original
        -- exclusions; omitted rows confer no permission to sell. M=1 means
        -- the announced candidate batch is complete, not that all bags are
        -- resolved. Off-merchant cash estimates still require the full scan.
        local batch = {}
        local needed = 12
        for _, row in ipairs(rows) do
            local cost = string.len(row) + 1
            if #batch >= 64 or payloadBytes + needed + cost > CAPACITY - 20 then
                if not merchantVisible or #batch == 0 then saleScanComplete = 0 end
                break
            end
            table.insert(batch, row)
            needed = needed + cost
        end
        if payloadBytes + needed > CAPACITY - 20 then saleScanComplete = 0 end
        rows = batch
        if saleScanComplete == 1 then
            appendLine(table.concat({'M','1',tostring(#rows),merchantVisible and '1' or '0'}, '\t'))
            for _, row in ipairs(rows) do appendLine(row) end
        else
            if payloadBytes + 10 <= CAPACITY - 20 then
                appendLine('M\t0\t0\t' .. (merchantVisible and '1' or '0'))
            end
        end
    end
    -- END MERCHANT CANDIDATE BATCH
    -- Optional talent/cast/aura records follow the priority quest data.
    -- One controller-requested talent, resolved by *name* to the real
    -- tree/index on this 3.3.5a client. The addon NEVER spends points.
    if observedTalentName ~= '' and GetNumTalentTabs and
            GetNumTalents and GetTalentInfo then
        local found = false
        for tree = 1, GetNumTalentTabs() do
            for index = 1, GetNumTalents(tree) do
                local name, _, _, _, rank, maximum, _, learnable =
                    GetTalentInfo(tree,index)
                if name == observedTalentName and type(rank) == 'number' and
                        type(maximum) == 'number' and maximum > 0 then
                    local can = learnable == nil and -1 or (learnable and 1 or 0)
                    local row = table.concat({'TL',tostring(tree),
                        tostring(index),tostring(rank),tostring(maximum),
                        tostring(can),safe(name,48)}, '\t')
                    if payloadBytes + string.len(row) + 1 <= CAPACITY - 20 then
                        appendLine(row)
                    end
                    found = true
                    break
                end
            end
            if found then break end
        end
    end
    -- Generic cast and aura state, shared by all combat classes. These
    -- are observations only; the controller performs class-specific policy.
    local castName, _, _, _, _, castEnd = UnitCastingInfo('player')
    if type(castName) == 'string' and type(castEnd) == 'number' then
        local ms = math.max(0, math.min(20000, math.floor(castEnd-GetTime()*1000)))
        local record = table.concat({'CT', safe(castName,44),tostring(ms)}, '\t')
        if payloadBytes + string.len(record) + 1 <= CAPACITY - 20 then
            appendLine(record)
        end
    end
    for _, aura in ipairs({{'player','AP',UnitBuff}, {'target','AT',UnitDebuff}}) do
        if aura[3] and UnitExists(aura[1]) then
            for index = 1, 12 do
                local name = aura[3](aura[1], index)
                if not name then break end
                local record = table.concat({aura[2],safe(name,44)}, '\t')
                if payloadBytes + string.len(record) + 1 <= CAPACITY - 20 then
                    appendLine(record)
                end
            end
        end
    end
    if isTruncated then table.insert(lines, 'E\tTRUNCATED') end
    return table.concat(lines, '\n') .. '\n'
end

local sequence = 0
local function publish()
    local ok, data = pcall(tickData)
    if not ok then
        data = 'E\tLUA_ERROR\t' .. safe(data, 80) .. '\n'
    end
    if string.len(data) > CAPACITY then data = 'E\tPAYLOAD_TOO_LONG\n' end
    local length = string.len(data)
    local checksum = 0
    for i = 1, length do
        checksum = (checksum + i * string.byte(data, i)) % 65536
    end
    sequence = (sequence + 1) % 256
    for i = 1, 4 do setPixel(i, unpack(MAGIC[i])) end
    setPixel(5, 3, length % 256, math.floor(length / 256))
    setPixel(6, sequence, checksum % 256, math.floor(checksum / 256))
    local index = 7
    for i = 1, length, 3 do
        setPixel(index, string.byte(data, i) or 0,
            string.byte(data, i + 1) or 0, string.byte(data, i + 2) or 0)
        index = index + 1
    end
    -- Clear unused cells so old payload cannot be misinterpreted as current data.
    while index <= COLS * ROWS do
        setPixel(index, 0, 0, 0)
        index = index + 1
    end
end

local elapsedTime = 0
canvas:SetScript('OnUpdate', function(_, elapsed)
    elapsedTime = elapsedTime + elapsed
    -- Faster verified target/cast observations without changing WoW spell timing.
    if elapsedTime < 0.15 then return end
    elapsedTime = 0
    publish()
end)

-- Explicit read-only audit of ALL occupied bag slots, including those
-- intentionally omitted from the sale-candidate telemetry.
local function auditVendorSlot(bag, slot)
    local link = GetContainerItemLink(bag, slot)
    if not link then return end
    local _, qty, locked = GetContainerItemInfo(bag, slot)
    local name, _, quality, _, _, itemType, subtype, _, equipLoc, _, price = GetItemInfo(link)
    local quest = GetContainerItemQuestInfo and GetContainerItemQuestInfo(bag, slot)
    -- Plain strings avoid client-specific formatting and hyperlink parsing.
    local itemId = string.match(link, 'item:(%d+)') or '?'
    local message = tostring(bag)..'/'..tostring(slot)..' '..tostring(name or 'Uncached item')
        ..' (#'..itemId..') x'..tostring(qty or '?')
        ..' | quality '..tostring(quality or '?')
        ..' | '..tostring(itemType or '?')..'/'..tostring(subtype or '?')
        ..' '..tostring(equipLoc or '')..' | '..tostring(price or '?')..'c each'
        ..' | quest '..(quest and 'yes' or (GetContainerItemQuestInfo and 'no' or 'unknown'))
        ..(locked and ' | locked' or '')
    DEFAULT_CHAT_FRAME:AddMessage(message)
end

local function auditVendorBags()
    DEFAULT_CHAT_FRAME:AddMessage('WotLKBuddy bag audit: all occupied slots (read-only)')
    for bag=0,4 do
        for slot=1,(GetContainerNumSlots(bag) or 0) do
            local ok, err = pcall(auditVendorSlot, bag, slot)
            if not ok then
                DEFAULT_CHAT_FRAME:AddMessage('Bag '..tostring(bag)..' slot '..tostring(slot)..': audit error '..tostring(err))
            end
        end
    end
end

SLASH_WOTLKBUDDY1 = '/wbt'
SlashCmdList['WOTLKBUDDY'] = function(msg)
    if msg == 'hide' then
        canvas:Hide()
        DEFAULT_CHAT_FRAME:AddMessage('WotLKBuddy telemetry hidden (/wbt show to resume).')
    elseif msg == 'show' then
        canvas:Show()
        DEFAULT_CHAT_FRAME:AddMessage('WotLKBuddy telemetry visible.')
    elseif msg == 'vendor' then
        auditVendorBags()
    else
        DEFAULT_CHAT_FRAME:AddMessage('WotLKBuddy telemetry: /wbt show, /wbt hide, or /wbt vendor')
    end
end

-- Native WoW Goal/Action heads-up display. Unlike an external Tk window,
-- this remains visible in exclusive-fullscreen WoW and is independent of the
-- RGB telemetry canvas. Python sets only an integer journal quest ID and a
-- bounded fixed phase using allowlisted slash commands. Live action text
-- (combat, loot, walking, casting) comes from the game itself.
local statusFrame = CreateFrame('Frame', 'WotLKBuddyStatusHUD', UIParent)
statusFrame:SetWidth(370)
statusFrame:SetHeight(105)
statusFrame:ClearAllPoints()
-- Anchor below the RGB telemetry grid near the top center-right.
-- Relative anchoring follows the grid across UI scales and resolutions,
-- leaving the upper-left player/party portrait area unobstructed.
statusFrame:SetPoint('TOP', canvas, 'BOTTOM', 0, -10)
statusFrame:SetFrameStrata('HIGH')
statusFrame:EnableMouse(false)
statusFrame:SetBackdrop({bgFile='Interface\\Buttons\\WHITE8X8'})
statusFrame:SetBackdropColor(0.04, 0.06, 0.10, 0.88)
local goalText = statusFrame:CreateFontString(nil, 'OVERLAY', 'GameFontNormal')
goalText:SetPoint('TOPLEFT', statusFrame, 'TOPLEFT', 9, -9)
goalText:SetWidth(352)
goalText:SetJustifyH('LEFT')
local actionText = statusFrame:CreateFontString(nil, 'OVERLAY', 'GameFontHighlightSmall')
actionText:SetPoint('TOPLEFT', goalText, 'BOTTOMLEFT', 0, -7)
actionText:SetWidth(352)
actionText:SetJustifyH('LEFT')

local destinationText = statusFrame:CreateFontString(nil,'OVERLAY','GameFontHighlightSmall')
destinationText:SetPoint('TOPLEFT',actionText,'BOTTOMLEFT',0,-4)
destinationText:SetWidth(352)
destinationText:SetJustifyH('LEFT')
destinationText:SetText('')
SLASH_WOTLKBUDDYCOORDS1='/wbtcoords'
SlashCmdList['WOTLKBUDDYCOORDS']=function(msg)
    local x,y,z,d=string.match(msg or '', '^(-?%d+) (-?%d+) (-?%d+) (%d+)$')
    if not x then x,y,z=string.match(msg or '', '^(-?%d+) (-?%d+) (-?%d+)$') end
    x,y,z,d=tonumber(x),tonumber(y),tonumber(z),tonumber(d)
    if x and y and z and math.abs(x)<=100000 and math.abs(y)<=100000 and math.abs(z)<=100000 and (not d or d<=999999) then
        if d then
            destinationText:SetText(string.format('Destination XYZ: %d, %d, %d (%d yd)',x,y,z,d))
        else
            destinationText:SetText(string.format('Destination XYZ: %d, %d, %d',x,y,z))
        end
    end
end

-- Explicit native bag operation, separate from the telemetry publisher.
SLASH_WOTLKBUDDYBAG1='/wbtbag'
SlashCmdList['WOTLKBUDDYBAG']=function(msg)
    local src,slot,id,bag,old=string.match(msg or '', '^(%d+) (%d+) (%d+) (%d+) (%d+)$')
    src,slot,id,bag,old=tonumber(src),tonumber(slot),tonumber(id),tonumber(bag),tonumber(old)
    if not src or src>4 or not bag or bag<1 or bag>4 or src==bag or
            not slot or slot<1 or slot>36 or not id or id<1 or id>99999999 or
            not old or old>99999999 then return end
    if not GetCursorInfo or GetCursorInfo() or UnitAffectingCombat('player') or
            (InCombatLockdown and InCombatLockdown()) or UnitIsDeadOrGhost('player') then return end
    if not PickupContainerItem or not PickupInventoryItem or not ClearCursor then return end
    local link=GetContainerItemLink(src,slot)
    local equipped=GetInventoryItemLink('player',19+bag)
    local actual=link and tonumber(string.match(link,'item:(%d+)'))
    local oldId=equipped and tonumber(string.match(equipped,'item:(%d+)')) or 0
    local _,_,locked=GetContainerItemInfo(src,slot)
    if actual~=id or oldId~=old or locked or not GetItemFamily or GetItemFamily(link)~=0 then return end
    if equipped and GetItemFamily(equipped)~=0 then return end
    local name,_,_,_,required,_,_,_,equipLoc=GetItemInfo(link)
    local capacity=observedBagSize(link)
    if not name or equipLoc~='INVTYPE_BAG' or (required or 0)>UnitLevel('player') or
            not capacity or capacity<=(GetContainerNumSlots(bag) or 0) then return end
    PickupContainerItem(src,slot)
    local kind,cursorId=GetCursorInfo()
    if kind=='item' and tonumber(cursorId)==id then
        PickupInventoryItem(19+bag)
    end
    if GetCursorInfo() then ClearCursor() end
end

local hudQuestId = 0
local hudQuestName = ''
local hudPhase = 'idle'
local hudTravelKind = ''
local hudTravelName = ''
local hudActivity = ''
-- BEGIN HUD STATIONARY WORK
-- The timer measures age of a real Python checkpoint, not process liveness.
local hudWorkKind, hudWorkDone, hudWorkTotal = '', 0, 0
local hudWorkSince, hudWorkAt = 0, 0
local workLabels = {
    routes='Searching alternate firing positions',
    patrol='Waiting for patrol changes (8 sec)',
    reclaim='Evaluating resurrection sites',
    reclaimwait='Watching for safe resurrection',
    ghostroute='Searching alternate corpse routes'
}
local workText = statusFrame:CreateFontString(nil,'OVERLAY','GameFontHighlightSmall')
workText:SetPoint('TOPLEFT',destinationText,'BOTTOMLEFT',0,-4)
workText:SetWidth(352)
workText:SetJustifyH('LEFT')
workText:SetText('')
SLASH_WOTLKBUDDYWORK1 = '/wbtwork'
SlashCmdList['WOTLKBUDDYWORK'] = function(message)
    local kind,done,total = string.match(message or '', '^(%a+) (%d+) (%d+)$')
    done,total=tonumber(done),tonumber(total)
    if not done or not total or done>9999 or total>9999 then return end
    if kind=='clear' then
        hudWorkKind=''
        workText:SetText('')
    elseif workLabels[kind] then
        if hudWorkKind~=kind then hudWorkSince=GetTime() end
        hudWorkKind,hudWorkDone,hudWorkTotal=kind,done,total
        hudWorkAt=GetTime()
        statusFrame:Show()
    end
end
local function updateWorkText()
    if hudWorkKind=='' then return end
    local age=math.max(0,math.floor(GetTime()-hudWorkAt))
    local duration=math.max(0,math.floor(GetTime()-hudWorkSince))
    local count=hudWorkTotal>0 and string.format('%d/%d | ',hudWorkDone,hudWorkTotal) or ''
    if age>=15 then
        workText:SetText(string.format('%s%d sec | No script update for %d sec',count,duration,age))
        workText:SetTextColor(1,0.65,0.25)
    else
        workText:SetText(string.format('%s%d sec | Last update %d sec ago',count,duration,age))
        workText:SetTextColor(0.6,0.9,0.6)
    end
end
-- END HUD STATIONARY WORK

-- BEGIN HUD ACTIVITY PRIORITY
local priorityText = statusFrame:CreateFontString(nil,'OVERLAY','GameFontHighlightSmall')
priorityText:SetPoint('TOPLEFT',workText,'BOTTOMLEFT',0,-4)
priorityText:SetWidth(352)
priorityText:SetJustifyH('LEFT')
priorityText:SetText('')
local priorityLabels = {
    objective='Active quest objective', delivery='Quest reward / delivery',
    pickup='Eligible quest offer', training='Due class training', firstaid='First Aid service'
}
SLASH_WOTLKBUDDYPRIORITY1='/wbtpriority'
SlashCmdList['WOTLKBUDDYPRIORITY']=function(message)
    local kind, raw = string.match(message or '', '^(%a+) (%w+)$')
    if kind=='clear' and raw=='unknown' then priorityText:SetText(''); return end
    local label=priorityLabels[kind]
    if not label then return end
    if raw=='unknown' then
        priorityText:SetText('Priority: '..label..' | distance unknown')
    elseif raw and string.match(raw,'^%d+$') and string.len(raw)<=6 then
        priorityText:SetText('Priority: '..label..' | start ~'..raw..' yd')
    else return end
    statusFrame:Show()
end
-- END HUD ACTIVITY PRIORITY

local hudLastAction = ''
local hudLastActive = 0
local phaseLabels = {
    idle='Waiting for next goal',
    hunt='Complete quest objectives',
    turnin='Turn in completed quest',
    quests='Accept available quests',
    train='Visit class trainer',
    gear='Check and equip upgrades',
    vendor='Visit merchant'
}
local function setQuestGoal(id)
    if hudQuestId ~= id then
        priorityText:SetText('')
        hudTravelKind, hudTravelName = '', ''
        hudActivity = ''
    end
    hudQuestId = id
    hudQuestName = ''
    if id > 0 and GetNumQuestLogEntries and GetQuestLogTitle then
        for i=1, GetNumQuestLogEntries() do
            local title, _, _, _, isHeader, _, _, _, qid =
                GetQuestLogTitle(i)
            if not isHeader and qid == id and type(title) == 'string' then
                hudQuestName = title
                break
            end
        end
    end
    if id > 0 and hudQuestName == '' then
        hudQuestName = 'Quest ' .. tostring(id)
    end
end
SLASH_WOTLKBUDDYGOAL1 = '/wbtgoal'
SlashCmdList['WOTLKBUDDYGOAL'] = function(message)
    local id = tonumber(message or '')
    if not id or id ~= math.floor(id) or id < 0 or id > 999999 then return end
    setQuestGoal(id)
    statusFrame:Show()
end
SLASH_WOTLKBUDDYPHASE1 = '/wbtphase'
SlashCmdList['WOTLKBUDDYPHASE'] = function(message)
    if phaseLabels[message or ''] then
        if hudPhase ~= message or message=='idle' then
            priorityText:SetText('')
            hudTravelKind, hudTravelName = '', ''
            hudActivity = ''
            destinationText:SetText('')
        end
        hudPhase = message
        statusFrame:Show()
    end
end

SLASH_WOTLKBUDDYSTATUS1 = '/wbtstatus'
SlashCmdList['WOTLKBUDDYSTATUS'] = function(message)
    local phase,id=string.match(message or '', '^(%a+) (%d+)$')
    id=tonumber(id)
    if not phaseLabels[phase or ''] or not id or id>999999 then return end
    SlashCmdList['WOTLKBUDDYGOAL'](tostring(id))
    SlashCmdList['WOTLKBUDDYPHASE'](phase)
end

-- BEGIN HUD NAVIGATION CONTEXT
-- These are presentation-only strings. They never influence targeting,
-- movement, quest telemetry, combat, or spell casts.
local function travelActionLabel(kind, target, questName)
    if kind == 'enemies' then
        return 'Navigating to ' ..
            ((questName and questName ~= '' and questName) or 'quest') .. ' enemies'
    elseif kind == 'npc' and target and target ~= '' then
        return 'Navigating to ' .. target
    elseif kind == 'deathrun' then
        return 'Navigating to own corpse'
    elseif kind == 'corpse' then
        return 'Navigating to quest corpse'
    elseif kind == 'firing' then
        return 'Navigating to firing position'
    elseif kind == 'planning' then
        return 'Planning a route around nearby enemies'
    elseif kind == 'retreat' then
        return 'Retreating to change approach'
    elseif kind == 'detour' then
        return 'Moving around enemy group'
    end
    return nil
end

SLASH_WOTLKBUDDYTRAVEL1 = '/wbttravel'
SlashCmdList['WOTLKBUDDYTRAVEL'] = function(message)
    if message == 'activityclear' then
        hudActivity = ''
    elseif message == 'assess' or message == 'range' then
        hudActivity = message
    elseif message == 'clear' then
        hudTravelKind, hudTravelName = '', ''
        hudActivity = ''
        destinationText:SetText('')
    elseif message == 'enemies' or message == 'corpse' or
            message == 'firing' or message == 'deathrun' or
            message == 'planning' or message == 'retreat' or message == 'detour' then
        hudTravelKind, hudTravelName = message, ''
    else
        -- Accept only a bounded NPC name, not an arbitrary Lua expression
        -- or command string. Names originate in validated quest profiles.
        local npc = string.match(message or '', "^npc ([A-Za-z][A-Za-z '%-]*)$")
        if not npc or string.len(npc) > 64 then return end
        hudTravelKind, hudTravelName = 'npc', npc
    end
    statusFrame:Show()
end
local tacticalLabels = {
    assess='Assessing nearby enemies and linked pull',
    range='Target out of range; adjusting approach'
}
SLASH_WOTLKBUDDYACTIVITY1 = '/wbtaction'
SlashCmdList['WOTLKBUDDYACTIVITY'] = function(message)
    if message == 'clear' then
        hudActivity = ''
    elseif tacticalLabels[message] then
        hudActivity = message
    else
        return
    end
    statusFrame:Show()
end
-- END HUD NAVIGATION CONTEXT

local statusElapsed = 0
statusFrame:SetScript('OnUpdate', function(_, elapsed)
    statusElapsed = statusElapsed + elapsed
    if statusElapsed < 0.20 then return end
    statusElapsed = 0
    if hudQuestId > 0 and hudQuestName == ('Quest '..hudQuestId) then
        setQuestGoal(hudQuestId)
    end
    local goal = phaseLabels[hudPhase] or phaseLabels.idle
    if hudQuestId > 0 then
        goal = goal .. ': ' .. hudQuestName
    end
    goalText:SetText('Goal: ' .. string.sub(goal, 1, 65))
    local action = phaseLabels[hudPhase] or 'Standing by'
    if UnitIsDeadOrGhost('player') then
        action = (UnitIsGhost('player') and (workLabels[hudWorkKind] or travelActionLabel(hudTravelKind, hudTravelName, hudQuestName) or 'Ghost: recovering corpse')) or 'Dead: awaiting spirit release'
    elseif LootFrame and LootFrame:IsShown() then
        action = 'Looting corpse'
    elseif ClassTrainerFrame and ClassTrainerFrame:IsShown() then
        action = 'Training Mage spells'
    elseif UnitCastingInfo and UnitCastingInfo('player') then
        local spell = UnitCastingInfo('player')
        action = 'Casting ' .. tostring(spell)
    elseif UnitChannelInfo and UnitChannelInfo('player') then
        local spell = UnitChannelInfo('player')
        action = 'Channeling ' .. tostring(spell)
    elseif UnitAffectingCombat('player') then
        action = 'Combat'
    elseif hudWorkKind~='' then
        action=workLabels[hudWorkKind]
    elseif tacticalLabels[hudActivity] then
        action = tacticalLabels[hudActivity]
    elseif travelActionLabel(hudTravelKind, hudTravelName, hudQuestName) then
        -- Keep the actual destination visible during paused Detour movement,
        -- steering corrections, and proactive hostile scans. GetUnitSpeed
        -- drops to zero during those pauses and must not hide the goal.
        action = travelActionLabel(hudTravelKind, hudTravelName, hudQuestName)
    elseif GetUnitSpeed and (GetUnitSpeed('player') or 0) > 0.2 then
        action = travelActionLabel(
            hudPhase == 'hunt' and 'enemies' or '', '', hudQuestName
        ) or 'Navigating'
    elseif hudPhase == 'hunt' then
        action = 'Searching for quest enemies'
    elseif hudPhase == 'turnin' then
        action = 'Interacting with quest giver'
    end
    updateWorkText()
    if action ~= hudLastAction then
        hudLastAction = action
        hudLastActive = GetTime()
        actionText:SetText('Action: ' .. string.sub(action, 1, 67))
    end
end)
statusFrame:Hide()
SLASH_WOTLKBUDDYHUD1 = '/wbthud'
SlashCmdList['WOTLKBUDDYHUD'] = function(message)
    if message == 'show' then statusFrame:Show()
    elseif message == 'hide' then statusFrame:Hide() end
end

queryCompletions()
publish()
)
    index,id,inv=tonumber(index),tonumber(id),tonumber(inv)
    local pending=pendingEquipBind
    if not pending or not index or index<1 or index>4 or pending.id~=id or
            pending.inv~=inv or pending.guid~=UnitGUID('player') or
            GetTime()>pending.untilTime or not safeEquipState() or
            equipmentPopup()~=index then return end
    pendingEquipBind=nil
    _G['StaticPopup' .. index .. 'Button1']:Click()
end
-- END VERIFIED EQUIPMENT BINDING

-- BEGIN VERIFIED EQUIPMENT REPAIR
SLASH_WOTLKBUDDYREPAIR1 = '/wbtrepair'
SlashCmdList['WOTLKBUDDYREPAIR'] = function(message)
    local entry,budget=string.match(message or '', '^(%d+) (%d+)$')
    entry,budget=tonumber(entry),tonumber(budget)
    if not entry or entry<1 or entry>=16777216 or not budget or
            budget<1 or budget>1000000 or UnitIsDeadOrGhost('player') or
            UnitAffectingCombat('player') or (InCombatLockdown and InCombatLockdown()) or
            not (MerchantFrame and MerchantFrame:IsShown()) or
            not (CanMerchantRepair and GetRepairAllCost and RepairAllItems and GetMoney) then return end
    if MerchantFrame.selectedTab and MerchantFrame.selectedTab~=1 then return end
    local guid=UnitGUID('target') or ''
    if not string.match(guid,'^0x[Ff]130%x%x%x%x%x%x%x%x%x%x%x%x$') or
            tonumber(string.sub(guid,7,12),16)~=entry then return end
    local capable=CanMerchantRepair()
    if capable~=true and capable~=1 then return end
    local cost,canRepair=GetRepairAllCost()
    if (canRepair==true or canRepair==1) and type(cost)=='number' and
            cost>0 and cost<=budget and cost<=GetMoney() then
        RepairAllItems()
    end
end
-- END VERIFIED EQUIPMENT REPAIR

-- BEGIN SPELLBOOK PROBE HELPER
-- Legacy WotLK clients can expose GetSpellName but lack
-- GetSpellBookItemInfo. Use the exact spellbook slot plus GetSpellLink's
-- spell ID as a fallback; never infer a spell ID from its name alone.
local function resolveSpellbook(name)
    if name == '' then return 0, 0, 'NO_REQUEST', 0 end
    local bookType = BOOKTYPE_SPELL or 'spell'
    if not GetSpellName and not GetSpellInfo then
        return 0, 0, 'NO_NAME_API', 0
    end
    local bestIndex, bestId, matches = 0, 0, 0
    local tabsAvailable = GetNumSpellTabs and GetSpellTabInfo
    local scanned = 0

    local function inspect(index)
        if index < 1 or index > 500 then return end
        local spellName = GetSpellName and GetSpellName(index, bookType)
        if not spellName and GetSpellInfo then
            spellName = GetSpellInfo(index, bookType)
        end
        if spellName ~= name then return end
        matches = matches + 1
        local id = nil
        if GetSpellBookItemInfo then
            local kind, itemId = GetSpellBookItemInfo(index, bookType)
            if (kind == 'SPELL' or kind == 'spell') and
                    type(itemId) == 'number' then
                id = itemId
            end
        end
        local validBookId = type(id) == 'number' and
            id > 0 and id == math.floor(id) and id < 2147483648 and
            GetSpellInfo and GetSpellInfo(id) == name
        if not validBookId and GetSpellLink then
            local link, linkedId = GetSpellLink(index, bookType)
            if type(linkedId) == 'number' then
                id = linkedId
            elseif type(link) == 'string' then
                id = tonumber(string.match(link, '|Hspell:(%d+)'))
            end
        end
        -- A linked or book-item ID must resolve back to the exact spell
        -- name. This prevents placing a wrong spell from a mismatched slot.
        if type(id) == 'number' and id == math.floor(id) and
                id > 0 and id < 2147483648 and GetSpellInfo and
                GetSpellInfo(id) == name then
            bestIndex, bestId = index, id
        end
    end

    if tabsAvailable then
        for tab = 1, math.min(12, GetNumSpellTabs() or 0) do
            local _, _, offset, count = GetSpellTabInfo(tab)
            local first = math.max(1, (offset or 0) + 1)
            local last = math.min(500, (offset or 0) + (count or 0))
            for index = first, last do
                scanned = scanned + 1
                inspect(index)
            end
        end
    end
    -- Some private 3.3.5a builds do not expose usable spell tabs. Search
    -- a bounded number of actual book slots instead (read-only).
    if scanned == 0 or matches == 0 then
        for index = 1, 160 do inspect(index) end
    end
    if bestIndex > 0 then return bestIndex, bestId, 'OK', matches end
    if matches > 0 then return 0, 0, 'NO_ID', matches end
    return 0, 0, 'NO_MATCH', 0
end
-- END SPELLBOOK PROBE HELPER

-- BEGIN ACTION SPELL IDENTITY AUDIT
-- Read-only: an action's numeric GetActionInfo value is NOT treated as
-- an authoritative spell ID on legacy/modified 3.3.5a clients. Compare
-- both a database spell ID and an exact player spellbook slot separately.
-- The icon checks are diagnostic only and never authorize key presses.
local function auditActionIdentity(actionSlot, rawId)
    local function query(func, ...)
        if type(func) ~= 'function' then return nil, nil, nil end
        local ok, a, b, c = pcall(func, ...)
        if not ok then return nil, nil, nil end
        return a, b, c
    end
    local bookType = BOOKTYPE_SPELL or 'spell'
    local rawName, _, rawIcon = query(GetSpellInfo, rawId)
    local bookName, _, bookIcon = query(GetSpellInfo, rawId, bookType)
    if not bookName then
        bookName = query(GetSpellName, rawId, bookType)
    end
    local link, linkedId = query(GetSpellLink, rawId, bookType)
    if type(linkedId) ~= 'number' and type(link) == 'string' then
        linkedId = tonumber(string.match(link, '|Hspell:(%d+)'))
    end
    local itemKind, itemId = query(GetSpellBookItemInfo, rawId, bookType)
    local resolved = 0
    for pass = 1, 2 do
        local candidate = pass == 1 and linkedId or itemId
        if type(candidate) == 'number' and candidate > 0 and
                candidate == math.floor(candidate) and
                candidate < 2147483648 and bookName then
            local candidateName = query(GetSpellInfo, candidate)
            if candidateName == bookName and
                    (candidate == linkedId or itemKind == 'SPELL' or
                     itemKind == 'spell') then
                resolved = candidate
                break
            end
        end
    end
    local actionIcon = query(GetActionTexture, actionSlot)
    local function matchIcon(expected)
        if not actionIcon or not expected then return '-1' end
        return tostring(actionIcon) == tostring(expected) and '1' or '0'
    end
    if not bookIcon and resolved > 0 then
        local _, _, resolvedIcon = query(GetSpellInfo, resolved)
        bookIcon = resolvedIcon
    end
    return rawName or '', bookName or '', resolved,
        matchIcon(rawIcon), matchIcon(bookIcon)
end
-- BEGIN VERIFIED ACTION SPELL RESOLVER
-- On stock clients the raw GetActionInfo value can be a spell database ID.
-- On this actual 3.3.5a client it is a spellBOOK slot, e.g. raw 9 -> 133.
-- Both interpretations must agree with the *visible action icon* and an
-- independently named spell. A conflict or absent icon is not a safe action.
local function resolveActionSpell(actionIndex, rawId)
    if type(rawId) ~= 'number' or rawId < 1 or
            rawId >= 2147483648 or rawId ~= math.floor(rawId) then
        return nil, nil
    end
    local dbName, bookName, bookId, dbIconMatch, bookIconMatch =
        auditActionIdentity(actionIndex, rawId)
    local dbId = dbIconMatch == '1' and dbName ~= '' and rawId or nil
    local slotId = bookIconMatch == '1' and bookName ~= '' and
        type(bookId) == 'number' and bookId > 0 and bookId or nil
    -- Shared spell textures can obscure identity: never choose a winner
    -- when two *different* valid spell IDs both match the icon.
    if dbId and slotId and dbId ~= slotId then
        return nil, nil
    end
    local spellId = slotId or dbId
    local name = slotId and bookName or dbName
    if not spellId or name == '' or not GetSpellInfo then
        return nil, nil
    end
    local ok, authoritativeName = pcall(GetSpellInfo, spellId)
    if not ok or authoritativeName ~= name then
        return nil, nil
    end
    return spellId, name
end
-- END VERIFIED ACTION SPELL RESOLVER

-- END ACTION SPELL IDENTITY AUDIT

-- Observe the actual visible button's action index and tooltip independently
-- of the legacy spellbook-ID interpretation. No action write on other pages.
local barTooltip
local bagTooltip
local bagSizes={}
local function observedBagSize(link)
    if bagSizes[link] then return bagSizes[link] end
    if not bagTooltip then
        local ok,tip=pcall(CreateFrame,'GameTooltip','WotLKBuddyBagSizeTooltip',UIParent,'GameTooltipTemplate')
        if not ok or not tip then return nil end
        bagTooltip=tip
    end
    if not bagTooltip.SetHyperlink then return nil end
    bagTooltip:SetOwner(UIParent,'ANCHOR_NONE')
    bagTooltip:ClearLines()
    local ok=pcall(bagTooltip.SetHyperlink,bagTooltip,link)
    local size
    if ok then
        for i=2,math.min(bagTooltip:NumLines() or 0,12) do
            local row=_G['WotLKBuddyBagSizeTooltipTextLeft'..i]
            local value=row and row:GetText()
            local n=value and tonumber(string.match(value,'^(%d+) Slot Bag$'))
            if n and n>=1 and n<=36 then size=n; break end
        end
    end
    bagTooltip:Hide()
    if size then bagSizes[link]=size end
    return size
end
local managedMageSpells = {
    Fireball=true, Frostbolt=true, ['Fire Blast']=true,
    ['Arcane Intellect']=true, ['Frost Armor']=true,
    Polymorph=true, ['Frost Nova']=true
}
local function visibleBarIdentity(button)
    if not GetActionBarPage or GetActionBarPage() ~= 1 then return nil end
    local frame = _G['ActionButton' .. button]
    if not frame or not GetActionInfo then return nil end
    if GetBonusBarOffset and GetBonusBarOffset()~=0 then return nil end
    -- Empty HD buttons can be hidden and have action=0/nil after PickupAction.
    -- Verify the logical page-one slot independently before requiring a visible icon.
    local baseKind,baseId=GetActionInfo(button)
    if (not baseKind or baseKind=='empty') and (not baseId or baseId==0) and
            (not HasAction or not HasAction(button)) and frame.GetID and frame:GetID()==button then
        local assigned=tonumber(frame.action)
        local attribute=frame.GetAttribute and tonumber(frame:GetAttribute('action'))
        if (not assigned or assigned==0 or assigned==button) and
                (not attribute or attribute==0 or attribute==button) then
            return 'empty',0,''
        end
    end
    if not frame:IsShown() then return nil end
    local actual = tonumber(frame.action)
    if frame.GetAttribute then
        local value=tonumber(frame:GetAttribute('action'))
        if value and actual and value~=actual then return nil end
        actual=actual or value
    end
    if ActionButton_GetPagedID then
        local ok,value=pcall(ActionButton_GetPagedID,frame)
        value=ok and tonumber(value) or nil
        if value and actual and actual~=value then return nil end
        actual=actual or value
    end
    if not actual and frame.GetID and frame:GetID()==button and
            (not GetBonusBarOffset or GetBonusBarOffset()==0) then actual=button end
    if actual~=button then return nil end
    local kind, rawId = GetActionInfo(actual)
    if not kind then return 'empty', 0, '' end
    if kind == 'item' and type(rawId)=='number' and rawId>0 and GetItemInfo then
        local name,_,_,_,_,itemType,subtype=GetItemInfo(rawId)
        if name and itemType=='Consumable' and subtype=='Food & Drink' then
            return 'fooddrink', rawId, name
        end
    end
    if kind ~= 'spell' then return kind, 0, '' end
    if not barTooltip then
        local ok, tip = pcall(CreateFrame,'GameTooltip','WotLKBuddyBarIdentityTooltip',UIParent,'GameTooltipTemplate')
        if not ok then return nil end
        barTooltip = tip
    end
    if not barTooltip.SetAction then return nil end
    barTooltip:SetOwner(UIParent,'ANCHOR_NONE')
    barTooltip:ClearLines()
    local ok = pcall(barTooltip.SetAction,barTooltip,actual)
    local line = _G['WotLKBuddyBarIdentityTooltipTextLeft1']
    local shown = ok and line and line:GetText() or nil
    local right=_G['WotLKBuddyBarIdentityTooltipTextRight1']
    local rank=right and right:GetText() or nil
    barTooltip:Hide()
    if not shown or shown=='' then return nil end
    -- The tooltip is independent of the raw DB-ID vs book-slot ambiguity.
    -- Match its name and (when available) rank against both icon-audited IDs.
    local dbName,bookName,bookId,dbOK,bookOK=auditActionIdentity(actual,rawId)
    local ids={}
    local function candidate(id,name,iconOK)
        if type(id)~='number' or id<=0 or name~=shown or iconOK~='1' then return end
        local n,r=GetSpellInfo(id)
        if n==shown and (not rank or rank=='' or not string.find(rank,'Rank',1,true) or r==rank) then ids[id]=true end
    end
    candidate(rawId,dbName,dbOK)
    candidate(bookId,bookName,bookOK)
    local chosen,count=nil,0
    for id in pairs(ids) do chosen=id;count=count+1 end
    if count~=1 then return nil end
    return 'spell',chosen,shown
end
local barEditEnabled = false
SLASH_WOTLKBUDDYBAR1 = '/wbtbar'
SlashCmdList['WOTLKBUDDYBAR'] = function(message)
    -- Commands come from the explicitly enabled keyboard controller.
    if UnitAffectingCombat('player') or UnitIsDeadOrGhost('player') then return end
    if message == 'inspect' then barEditEnabled = true; return end
    local op,b,sid,newId=string.match(message,'^(%a+) (%d+) (%d+) (%d+)$')
    if not op then op,b,sid=string.match(message,'^(%a+) (%d+) (%d+)$') end
    local button, spellId = tonumber(b), tonumber(sid)
    if not barEditEnabled or not button or button<1 or button>10 or not spellId
            or spellId<1 or not GetCursorInfo or GetCursorInfo() then return end
    local kind, observedId, name = visibleBarIdentity(button)
    if op == 'clear' and kind=='fooddrink' and observedId==spellId and PickupAction and ClearCursor then
        PickupAction(button)
        ClearCursor()
    elseif op == 'clear' and kind == 'spell' and observedId == spellId then
        -- Only remove an unwanted spell or an independently verified duplicate.
        local duplicate = false
        for i=1,10 do
            if i~=button then
                local k,id,n=visibleBarIdentity(i)
                if k=='spell' and n==name and slotHasDigitBinding(i) then duplicate=true end
            end
        end
        if (not managedMageSpells[name] or duplicate) and PickupAction and ClearCursor then
            PickupAction(button)
            ClearCursor()
        end
    elseif op=='upgrade' and kind=='spell' and observedId==spellId and managedMageSpells[name] and slotHasDigitBinding(button) then
        local index,id=resolveSpellbook(name)
        if index>0 and id==tonumber(newId) and id~=observedId and PickupSpell and PlaceAction and ClearCursor then
            local _,oldRank=GetSpellInfo(observedId)
            local _,newRank=GetSpellInfo(id)
            local oldN=tonumber(string.match(oldRank or '', '%d+')) or 0
            local newN=tonumber(string.match(newRank or '', '%d+')) or 0
            if newN>oldN then
                PickupSpell(index,BOOKTYPE_SPELL or 'spell')
                if GetCursorInfo()=='spell' then PlaceAction(button) end
                ClearCursor()
            end
        end
    elseif op == 'put' and kind == 'empty' and slotHasDigitBinding(button) then
        local wanted = GetSpellInfo and GetSpellInfo(spellId)
        if not wanted or not managedMageSpells[wanted] then return end
        for i=1,10 do
            local k,id,n=visibleBarIdentity(i)
            if k=='spell' and n==wanted then return end
            if not k then
                -- An ambiguous unrelated button must not prevent placing a
                -- learned spell into a separately verified empty button.
                local rawKind,rawId=GetActionInfo(i)
                if rawKind=='spell' then
                    local dbName,bookName=auditActionIdentity(i,rawId)
                    if (not dbName or dbName=='') and (not bookName or bookName=='') then return end
                    if dbName==wanted or bookName==wanted then return end
                elseif not rawKind then return end
            end
        end
        local index, id = resolveSpellbook(wanted)
        if index>0 and id==spellId and PickupSpell and PlaceAction and ClearCursor then
            PickupSpell(index,BOOKTYPE_SPELL or 'spell')
            if GetCursorInfo()=='spell' then PlaceAction(button) end
            ClearCursor()
        end
    end
end

-- HD clients can expose a separate starting-area map (DeathknellStart)
-- whose yard dimensions differ from the standard Tirisfal map. Select
-- the actual parent map before reading *either* normalized position.
local tirisfalMapIndex = nil
local function selectGhostMap()
    SetMapToCurrentZone()
    if not GetMapInfo or GetMapInfo() ~= 'DeathknellStart' then return end
    if not SetMapZoom or not GetMapZones then return end
    -- WotLK Eastern Kingdoms is continent index 2. Verify the actual
    -- texture token rather than assuming the localized name or zone index.
    if tirisfalMapIndex then
        SetMapZoom(2, tirisfalMapIndex)
        if GetMapInfo() == 'Tirisfal' then return end
        tirisfalMapIndex = nil
    end
    local names = {GetMapZones(2)}
    for index = 1, #names do
        if names[index] == 'Tirisfal Glades' then
            SetMapZoom(2, index)
            if GetMapInfo() == 'Tirisfal' then
                tirisfalMapIndex = index
                return
            end
        end
    end
    -- Localized or custom zone names: discover the canonical texture once.
    for index = 1, #names do
        SetMapZoom(2, index)
        if GetMapInfo() == 'Tirisfal' then
            tirisfalMapIndex = index
            return
        end
    end
    SetMapToCurrentZone()
end

local recentKills = {}
local killSequence = 0
local lootSequence = 0
local killFrame = CreateFrame('Frame')
killFrame:RegisterEvent('COMBAT_LOG_EVENT_UNFILTERED')
killFrame:RegisterEvent('LOOT_OPENED')
killFrame:SetScript('OnEvent', function(_, event, ...)
    if event == 'LOOT_OPENED' then lootSequence = lootSequence + 1; return end
    -- Original 3.3.5a combat log arguments (no modern hideCaster/raidFlags).
    local timestamp, subevent, sourceGUID, sourceName, sourceFlags, destGUID, destName = ...
    if subevent == 'PARTY_KILL' and sourceGUID == UnitGUID('player') and
            type(destGUID) == 'string' and string.match(destGUID, '^0x[Ff]130%x%x%x%x%x%x%x%x%x%x%x%x$') then
        killSequence = killSequence + 1
        table.insert(recentKills, {seq=killSequence, guid=destGUID, name=destName or '', time=GetTime()})
        while #recentKills > 12 do table.remove(recentKills, 1) end
    end
end)

-- BEGIN TRAINER SERVICE AUDIT
local function trainerServiceRows()
    local total = GetNumTrainerServices() or 0
    local services = {}
    local available, unavailable, used, headers, collapsed, unknown = 0,0,0,0,0,0
    for i=1,math.min(total,10000) do
        local name, rank, category, expanded = GetTrainerServiceInfo(i)
        if category == 'available' and name then
            available = available + 1
            local cost = GetTrainerServiceCost and GetTrainerServiceCost(i)
            local required = GetTrainerServiceLevelReq and GetTrainerServiceLevelReq(i)
            if type(cost)=='number' and cost>=0 and type(required)=='number' and required>=0 then
                table.insert(services, table.concat({'Y', tostring(i), safe(name,55),
                    safe(rank,25), tostring(cost), tostring(required)}, '\t'))
            end
        elseif category == 'unavailable' then unavailable = unavailable + 1
        elseif category == 'used' then used = used + 1
        elseif category == 'header' then
            headers = headers + 1
            if not expanded or expanded==0 then collapsed = collapsed + 1 end
        else unknown = unknown + 1 end
    end
    local filter = GetTrainerServiceTypeFilter and GetTrainerServiceTypeFilter('available')
    local enabled = (filter==true or filter==1) and 1 or 0
    local complete = (total<=10000 and unknown==0 and available==#services and
                      collapsed==0 and enabled==1) and 1 or 0
    local audit = {total,available,unavailable,used,headers,collapsed,unknown,enabled,complete}
    return services, audit
end
-- END TRAINER SERVICE AUDIT

local function tickData()
    if GetTime() < completionRefreshUntil then queryCompletions() end
    local lines = {}
    local isTruncated = false
    local payloadBytes = 0
    -- Always reserve room for a terminal truncation marker.
    local function appendLine(line)
        if payloadBytes + string.len(line) + 1 > CAPACITY - 20 then
            isTruncated = true
            return false
        end
        table.insert(lines, line)
        payloadBytes = payloadBytes + string.len(line) + 1
        return true
    end
    local hp = UnitHealth('player') or 0
    local maxhp = UnitHealthMax('player') or 0
    -- Keep player and corpse markers on the same zone map. Do not change
    -- a world map the player is currently inspecting.
    local ghostMap = UnitIsGhost('player') and SetMapToCurrentZone and
        not (WorldMapFrame and WorldMapFrame:IsShown())
    if ghostMap then selectGhostMap() end
    local px, py = GetPlayerMapPosition('player')
    local guid = UnitGUID('player') or ''
    local zone = GetZoneText() or ''
    local combat = UnitAffectingCombat('player') and 1 or 0
    local dead = UnitIsDeadOrGhost('player') and 1 or 0
    local target = UnitExists('target') and (UnitGUID('target') or '') or ''
    local playerLine = table.concat({
        'P', safe(UnitName('player'), 50), safe(guid, 32),
        tostring(UnitLevel('player') or 0), tostring(hp), tostring(maxhp),
        tostring(combat), tostring(dead),
        string.format('%.5f', px or 0), string.format('%.5f', py or 0),
        tostring(GetCurrentMapContinent() or 0), tostring(GetCurrentMapZone() or 0),
        safe(zone, 55), safe(target, 32),
        safe(UnitName('target'), 50),
    }, '\t')
    appendLine(playerLine)
    if UnitXP and UnitXPMax then
        appendLine(table.concat({'PX', tostring(UnitXP('player') or 0),
            tostring(UnitXPMax('player') or 0)}, '\t'))
    end
    appendLine('LK\t' .. tostring(lootSequence))
    for i = #recentKills, 1, -1 do
        local k = recentKills[i]
        if GetTime()-k.time <= 90 then
            appendLine(table.concat({'KD',tostring(k.seq),safe(k.guid,32),safe(k.name,50)}, '\t'))
        end
    end
    -- Ghost is distinct from an unreleased corpse; only expose UI state.
    local ghost = UnitIsGhost('player') and 1 or 0
    local release = 0
    local retrieve = 0
    for i = 1, (STATICPOPUP_NUMDIALOGS or 4) do
        local popup = _G['StaticPopup' .. i]
        local button = _G['StaticPopup' .. i .. 'Button1']
        if popup and popup:IsShown() and button and button:IsEnabled() then
            if popup.which == 'DEATH' then release = 1 end
            if popup.which == 'RECOVER_CORPSE' then retrieve = 1 end
        end
    end
    local deathFields = {'DS', tostring(ghost), tostring(release), tostring(retrieve)}
    if ghostMap and GetCorpseMapPosition and GetMapInfo and
            (not GetCurrentMapDungeonLevel or (GetCurrentMapDungeonLevel() or 0) == 0) then
        local mapName = GetMapInfo()
        local cx, cy = GetCorpseMapPosition()
        local function validXY(x, y)
            return type(x) == 'number' and type(y) == 'number' and
                x >= 0 and x <= 1 and y >= 0 and y <= 1 and (x ~= 0 or y ~= 0)
        end
        if mapName and string.match(mapName, '^[A-Za-z0-9_]+$') and
                validXY(cx, cy) and validXY(px, py) then
            table.insert(deathFields, mapName)
            table.insert(deathFields, string.format('%.7f', cx))
            table.insert(deathFields, string.format('%.7f', cy))
        end
    end
    appendLine(table.concat(deathFields, '\t'))
    -- Optional, read-only WorldFrame hover: a name is only exported if the
    -- cursor is over the 3-D world, not a bag/chat/tooltip/action bar region.
    -- Python correlates this with a double-observed GO template/GUID and
    -- world distance before permitting any right-click.
    local hoveredWorldName, hoveredGuid, hoveredDead = '', '', '0'
    if GetMouseFocus and GetMouseFocus() == WorldFrame and
            GameTooltip and GameTooltip:IsShown() and
            GameTooltipTextLeft1 then
        hoveredWorldName = safe(GameTooltipTextLeft1:GetText(), 75)
        if UnitExists('mouseover') and UnitIsDead('mouseover') then
            hoveredGuid = UnitGUID('mouseover') or ''
            hoveredDead = hoveredGuid ~= '' and '1' or '0'
        end
    end
    local targeting = SpellIsTargeting and SpellIsTargeting() and '1' or '0'
    appendLine(table.concat({'G', hoveredWorldName, targeting, hoveredGuid, hoveredDead}, '\t'))
    -- Prioritize explicitly requested spellbook probes ahead of optional
    -- quest detail, gear, and merchant records so a busy frame cannot
    -- silently drop the result. SD always acknowledges the request.
    if observedAbilityName ~= '' and GetTime() < observedAbilityUntil then
        local bookIndex, spellId, status, matches =
            resolveSpellbook(observedAbilityName)
        appendLine(table.concat({'SD', safe(observedAbilityName,48),
            status, tostring(matches)}, '\t'))
        if bookIndex > 0 then
            appendLine(table.concat({'SF', tostring(bookIndex),
                tostring(spellId), safe(observedAbilityName,48)}, '\t'))
        end
    end
    -- BEGIN ACTIONBAR OBSERVATIONS
    -- Main bar observations are *priority* telemetry. Publishing these
    -- before quest/gear/merchant rows prevents omitted AS/ES data from
    -- causing repeated placement. AB never authorizes an input: its last
    -- field says whether the slot's digit key was independently verified.
    -- The 1-0 keys operate on the CURRENT visible main bar page.
    -- The same physical keys can select a different set of underlying
    -- action indexes after changing page; never trust base indices alone.
    local page = GetActionBarPage and GetActionBarPage() or 0
    if type(page) ~= 'number' or page < 1 or page > 6 or
            page ~= math.floor(page) then page = 0 end
    local freeAction = 0
    appendLine('AH\t' .. (GetActionInfo and '1' or '0'))
    if GetActionInfo then
        for slot = 1, 10 do
            local actionIndex = page > 1 and ((page-1)*12+slot) or slot
            local keyOK = page > 0 and slotHasDigitBinding(slot)
            local kind, rawId = GetActionInfo(actionIndex)
            if not kind then
                if keyOK and freeAction == 0 then
                    freeAction = slot
                end
            elseif kind == 'spell' then
                local id, name = resolveActionSpell(actionIndex, rawId)
                if id and name then
                    appendLine(table.concat({'AB', tostring(slot),
                        tostring(id), safe(name,44),
                        keyOK and '1' or '0'}, '\t'))
                    if keyOK then
                        local usable = IsUsableAction and IsUsableAction(slot) and 1 or 0
                        local inRange = IsActionInRange and IsActionInRange(slot)
                        local range = inRange == nil and -1 or (inRange == 1 and 1 or 0)
                        local cooldown = 0
                        if GetActionCooldown then
                            local start, duration, enabled = GetActionCooldown(slot)
                            if enabled == 1 and type(start) == 'number' and
                                    type(duration) == 'number' then
                                cooldown = math.max(0, math.min(300000,
                                    math.floor(1000*(start+duration-GetTime()))))
                            end
                        end
                        appendLine(table.concat({'AS', tostring(slot),
                            tostring(id), safe(name,44), tostring(usable),
                            tostring(range), tostring(cooldown)}, '\t'))
                    end
                end
            end
        end
    end
    if freeAction > 0 then
        appendLine('ES\t' .. tostring(freeAction))
    end
    -- BEGIN RAW ACTIONBAR AUDIT
    -- Read-only raw actionbar inspection. WoW 3.3.5a can page the
    -- visible primary bar (12 buttons per page). GetActionInfo(7) may be
    -- different from the visible button 7 when another page is selected.
    -- These rows must NEVER authorize PlaceAction or a guessed key press.
    appendLine('APG\t' .. tostring(page))
    if GetActionInfo then
        for button = 1, 10 do
            for view = 1, (page > 1 and 2 or 1) do
                local index = view == 1 and button or ((page-1)*12+button)
                local kind, id = GetActionInfo(index)
                if (not kind or kind=='empty') and (not HasAction or not HasAction(index)) then kind,id='empty',0 end
                local name = ''
                if kind == 'spell' and type(id) == 'number' then
                    local _, resolvedName = resolveActionSpell(index, id)
                    name = resolvedName or ''
                elseif kind == 'macro' and GetActionText then
                    name = GetActionText(index) or ''
                end
                -- Emit empty positions too: an unreported slot must be
                -- distinguishable from a genuinely empty position.
                local row = table.concat({'AR', view == 1 and 'base' or 'visible',
                    tostring(button), tostring(index), safe(kind or 'empty',24),
                    type(id) == 'number' and tostring(math.floor(id)) or '0',
                    safe(name,44), slotHasDigitBinding(button) and '1' or '0'}, '\t')
                appendLine(row)
            end
        end
    end
    -- END RAW ACTIONBAR AUDIT
    -- BEGIN ACTION IDENTITY TELEMETRY
    -- AX is purely diagnostic. Keep AS / legacy F unchanged until the
    -- user confirms which interpretation actually matches visible spells.
    if GetActionInfo then
        for button = 1, 10 do
            local index = page > 1 and (page-1)*12+button or button
            local kind, rawId = GetActionInfo(index)
            if kind == 'spell' and type(rawId) == 'number' and
                    rawId > 0 and rawId < 2147483648 then
                local dbName, bookName, bookId, dbIconOK, bookIconOK =
                    auditActionIdentity(index, rawId)
                appendLine(table.concat({'AX', tostring(button),
                    tostring(index), tostring(rawId),
                    safe(dbName,44), safe(bookName,44),
                    tostring(bookId), dbIconOK, bookIconOK}, '\t'))
            end
        end
    end
    -- END ACTION IDENTITY TELEMETRY
    -- END ACTIONBAR OBSERVATIONS
    if barEditEnabled and page==1 then
        for button=1,10 do
            local kind,id,name=visibleBarIdentity(button)
            if kind then
                appendLine(table.concat({'HV',tostring(button),kind,tostring(id),safe(name,44)}, '\t'))
            end
        end
    end
    -- Inventory tracking is read only. Match ItemId exactly against source
    -- Horde XML and report current inventory count in each fresh frame.
    if trackedQuestItemId > 0 and GetItemCount then
        local counted = GetItemCount(trackedQuestItemId, false)
        if type(counted) == 'number' and counted >= 0 and
                counted == math.floor(counted) and counted <= 200000 then
            -- GetItemInfo may initially return nil until the client caches
            -- the item. Keep reporting the ID and quantity, but never
            -- invent a journal item name when the lookup is unavailable.
            local itemName = GetItemInfo and GetItemInfo(trackedQuestItemId)
            appendLine(table.concat({'J', tostring(trackedQuestItemId),
                tostring(counted), safe(itemName, 65)}, '\t'))
        end
    end
    -- Optional status extension: no new protocol version is required. If the
    -- status line cannot fit, the existing truncation marker prevents guessing.
    local mana = UnitMana('player') or 0
    local maxmana = UnitManaMax('player') or 0
    local free, capacity = 0, 0
    for bag = 0, 4 do
        local slots = GetContainerNumSlots(bag) or 0
        capacity = capacity + slots
        for slot = 1, slots do
            local texture = GetContainerItemInfo(bag, slot)
            if not texture then free = free + 1 end
        end
    end
    -- Some WotLK builds may not expose durability on all equip slots.
    -- Report -1 when unavailable instead of assuming equipment is healthy.
    local durability = -1
    if GetInventoryItemDurability then
        for slot = 1, 19 do
            local now, maximum = GetInventoryItemDurability(slot)
            if now and maximum and maximum > 0 then
                local percent = math.floor(100 * now / maximum + 0.5)
                if durability < 0 or percent < durability then
                    durability = percent
                end
            end
        end
    end
    local talents = -1
    if UnitCharacterPoints then
        talents = UnitCharacterPoints('player') or -1
    end
    local _, classToken = UnitClass('player')
    local _, raceToken = UnitRace('player')
    appendLine(table.concat({'S', tostring(mana), tostring(maxmana),
        tostring(free), tostring(capacity), tostring(durability),
        tostring(talents), tostring(GetMoney() or 0),
        safe(classToken, 18), safe(raceToken, 18)}, '\t'))
    -- Combat observation. Creature entry is encoded in the 3.3.5a UnitGUID
    -- as 0xF130 + six hex digits for entry + six for spawn ID. Never infer it
    -- from localized NPC names or the currently selected target label.
    local targetGuid = UnitExists('target') and UnitGUID('target') or ''
    local targetEntry = 0
    if type(targetGuid) == 'string' and string.match(targetGuid, '^0x[Ff]130%x%x%x%x%x%x%x%x%x%x%x%x$') then
        targetEntry = tonumber(string.sub(targetGuid, 7, 12), 16) or 0
    end
    local targetHealth = UnitExists('target') and (UnitHealth('target') or 0) or 0
    local targetMax = UnitExists('target') and (UnitHealthMax('target') or 0) or 0
    local targetDead = UnitExists('target') and UnitIsDead('target') and 1 or 0
    local canAttack = UnitExists('target') and UnitCanAttack('player', 'target') and 1 or 0
    local targetRange = -1
    if UnitExists('target') and IsSpellInRange then
        local ok, value = pcall(IsSpellInRange, 'Fireball', 'target')
        if ok and value ~= nil then targetRange = value == 1 and 1 or 0 end
    end
    -- A hostile target is authorized for *defensive* combat only when
    -- target-of-target resolves to this exact player GUID, not merely because
    -- it is an attackable unit near the travel path.
    local attackingPlayer = '-1'
    if UnitExists('target') and UnitExists('targettarget') then
        attackingPlayer = UnitGUID('targettarget') == guid and '1' or '0'
    end
    -- Reaction 1..3 is an actively hostile (red) NPC faction; reaction 4
    -- is neutral (yellow) and must not be preemptively attacked.
    local reaction = UnitExists('target') and UnitReaction and
        UnitReaction('target', 'player') or nil
    if type(reaction) ~= 'number' or reaction < 1 or reaction > 8 then
        reaction = 0
    end
    appendLine(table.concat({'T', tostring(targetEntry), tostring(targetHealth),
        tostring(targetMax), tostring(targetDead), tostring(canAttack),
        tostring(targetRange), attackingPlayer, tostring(reaction),
        tostring(UnitExists('target') and UnitLevel('target') or 0),
        tostring(UnitExists('target') and UnitClassification('target') or ''),
        safe(UnitExists('target') and UnitCreatureType and UnitCreatureType('target') or '', 32)}, '\t'))
    local function known(spellId)
        if not IsSpellKnown then return -1 end
        local ok, value = pcall(IsSpellKnown, spellId)
        if not ok or value == nil then return -1 end
        return value and 1 or 0
    end
    local arcane = 0
    local armor = 0
    for i = 1, 40 do
        local name = UnitBuff('player', i)
        if not name then break end
        if name == 'Arcane Intellect' then arcane = 1 end
        if name == 'Frost Armor' or name == 'Ice Armor' or name == 'Mage Armor' then armor = 1 end
    end
    appendLine(table.concat({'B', tostring(known(1459)), tostring(arcane),
        tostring(known(168)), tostring(armor), tostring(known(133))}, '\t'))

    -- Read-only Mage sustenance telemetry: exact known conjured item IDs and
    -- verified bag/slot for the best available stack. The addon NEVER casts
    -- conjuration or uses food; the armed external controller decides.
    local conjuredFood = {5349, 1113, 1114, 1487, 8075, 8076, 22895, 22019}
    local conjuredWater = {5350, 2288, 2136, 3772, 8077, 8078, 8079, 30703, 22018}
    local function scanConjured(ids)
        local rankById = {}
        for rank, id in ipairs(ids) do rankById[id] = rank end
        local total, bestRank, bestBag, bestSlot, bestItem = 0, 0, -1, 0, 0
        for bag = 0, 4 do
            local slots = GetContainerNumSlots(bag) or 0
            for slot = 1, slots do
                local link = GetContainerItemLink(bag, slot)
                local id = link and tonumber(string.match(link, 'item:(%d+)'))
                local rank = id and rankById[id] or nil
                if rank then
                    local _, qty, locked = GetContainerItemInfo(bag, slot)
                    if type(qty) == 'number' and qty > 0 and not locked then
                        total = total + qty
                        if rank > bestRank then
                            bestRank, bestBag, bestSlot, bestItem = rank, bag, slot, id
                        end
                    end
                end
            end
        end
        return math.min(5000, total), bestBag, bestSlot, bestItem
    end
    local foodCount, foodBag, foodSlot, foodItem = scanConjured(conjuredFood)
    local waterCount, waterBag, waterSlot, waterItem = scanConjured(conjuredWater)
    -- Known instant healing potions only; observe, never use from Lua.
    local healingRanks = {[118]=1,[858]=2,[929]=3,[1710]=4,[3928]=5,
        [13446]=6,[22829]=7,[33447]=8}
    local potionBag,potionSlot,potionID,potionQty,potionRank = -1,0,0,0,0
    if GetContainerItemCooldown and GetContainerItemQuestInfo and GetItemInfo then
        for bag=0,4 do
            for slot=1,(GetContainerNumSlots(bag) or 0) do
                local link=GetContainerItemLink(bag,slot)
                local id=link and tonumber(string.match(link,'item:(%d+)'))
                local rank=id and healingRanks[id]
                if rank and rank>potionRank then
                    local _,qty,locked=GetContainerItemInfo(bag,slot)
                    local _,_,_,_,required=GetItemInfo(link)
                    local start,duration,enabled=GetContainerItemCooldown(bag,slot)
                    if qty and qty>0 and not locked and required and
                        required<=UnitLevel('player') and enabled==1 and
                        start and duration and (duration==0 or start+duration<=GetTime()) and
                        not GetContainerItemQuestInfo(bag,slot) then
                        potionBag,potionSlot,potionID,potionQty,potionRank=bag,slot,id,qty,rank
                    end
                end
            end
        end
    end
    -- First aid supplies: known bandage items (observe the best stack) and
    -- total linen cloth held. Crafting and use decisions live in Python.
    local clothIds = {[2589]=1,[2592]=2,[4306]=3,[4338]=4,[14047]=5,[21877]=6,[33470]=7}
    local clothTotals,bandageTotals = {0,0,0,0,0,0,0}, {0,0,0,0,0,0,0,0,0,0,0,0,0,0}
    local owner = UnitGUID('player')
    if owner ~= firstAidOwner then firstAidRank,firstAidOwner = -1,owner end
    local aidOpen = firstAidVisible() and 1 or 0
    if aidOpen==1 then
        local observed = firstAidRecipes()
        firstAidRank=observed
    end
    local learned = firstAidRank
    local skill,skillCap = 0,0
    if GetNumSkillLines and GetSkillLineInfo then
        for i=1,GetNumSkillLines() do
            local name,header,_,value,_,_,cap = GetSkillLineInfo(i)
            if not header and name=='First Aid' then
                skill,skillCap=tonumber(value) or 0,tonumber(cap) or 0
                break
            end
        end
    end
    local bandageBag,bandageSlot,bandageID,bandageQty,bandageRank = -1,0,0,0,0
    local clothCount = 0
    for bag=0,4 do
        for slot=1,(GetContainerNumSlots(bag) or 0) do
            local link=GetContainerItemLink(bag,slot)
            local id=link and tonumber(string.match(link,'item:(%d+)'))
            if id and clothIds[id] then
                local _,qty,locked=GetContainerItemInfo(bag,slot)
                if type(qty)=='number' and qty>0 and not locked then
                    clothTotals[clothIds[id]]=clothTotals[clothIds[id]]+qty
                    if id==2589 then clothCount=clothCount+qty end
                end
            end
            local rank=id and bandageRanks[id]
            if rank then
                local _,qty,locked=GetContainerItemInfo(bag,slot)
                if type(qty)=='number' and qty>0 and not locked then
                    bandageTotals[rank]=bandageTotals[rank]+qty
                    if rank>bandageRank or (rank==bandageRank and qty>bandageQty) then
                        bandageBag,bandageSlot,bandageID,bandageQty,bandageRank =
                            bag,slot,id,qty,rank
                    end
                end
            end
        end
    end
    clothCount = math.min(5000, clothCount)
    if bandageQty == 0 then bandageBag,bandageSlot,bandageID = -1,0,0 end
    appendLine(table.concat({'X', tostring(known(587)), tostring(known(5504)),
        tostring(foodCount), tostring(waterCount),
        tostring(foodBag), tostring(foodSlot), tostring(foodItem),
        tostring(waterBag), tostring(waterSlot), tostring(waterItem),
        tostring(potionBag), tostring(potionSlot), tostring(potionID), tostring(potionQty),
        tostring(bandageBag), tostring(bandageSlot), tostring(bandageID),
        tostring(bandageQty), tostring(clothCount), tostring(learned),
        tostring(skill), tostring(skillCap), table.concat(clothTotals,'\t'),
        table.concat(bandageTotals,'\t'), tostring(aidOpen)}, '\t'))
    -- BEGIN HEARTHSTONE TELEMETRY
    do
    -- Bind map and remaining stone cooldown, from the server's own state.
    -- Hearthstone is not an equippable bag; observe its exact slot separately.
    -- The ride is verified through position telemetry, never through this row.
    local hearthMap,hearthCd,bindName = -1,-1,''
    if GetBindLocation then
        -- WotLK 3.3.5's native hearth API: GetBindLocation() returns the
        -- bound subzone name (e.g. 'Brill'). GetHearthstoneInfo is a 4.x+
        -- API and GetHomeContinent/GetHomeZone are Vanilla/TBC-era: this
        -- client has neither, so both guards below were always false and
        -- the bot could not observe a bind that had actually succeeded
        -- (runs 20261129-074831 and 20261129-162321). Python resolves the
        -- map from this town name; the row stays tab-separated.
        local ok,name = pcall(GetBindLocation)
        if ok and type(name) == 'string' and name ~= '' and name ~= HOME_INN then
            bindName = name
        end
    elseif GetHearthstoneInfo then
        -- Unbound returns nil or a 0,0 point; a real bind never sits at 0,0.
        -- Map id 0 (Eastern Kingdoms) is valid, so the point decides bound.
        local ok,m,x,y = pcall(GetHearthstoneInfo)
        if ok and m and x and y and x > 0 and y > 0 and m >= 0 then
            hearthMap = m
        end
    elseif GetHomeContinent and GetHomeZone then
        -- 3.3.5 clients have no GetHearthstoneInfo (retail-era API; run
        -- 20261129-074831 proved the guard above never fired on this
        -- client). The home bind is GetHomeContinent()+GetHomeZone(),
        -- removed in 4.x: zone 0/nil means unbound, continent is the map.
        local okC,c = pcall(GetHomeContinent)
        local okZ,z = pcall(GetHomeZone)
        if okC and c and c >= 0 and okZ and z and z > 0 then
            hearthMap = c
        end
    end
    if GetItemCooldown then
        local start,duration = GetItemCooldown(6948)
        if start and duration and duration>0 and start+duration>GetTime() then
            hearthCd=math.ceil(start+duration-GetTime())
        else
            hearthCd=0
        end
    end
    local stoneBag,stoneSlot = -1,0
    if GetContainerItemLink then
        for bag=0,4 do
            for slot=1,(GetContainerNumSlots(bag) or 0) do
                local link=GetContainerItemLink(bag,slot)
                if link and tonumber(string.match(link,'item:(%d+)'))==6948 then
                    local _,_,locked=GetContainerItemInfo(bag,slot)
                    if not locked then stoneBag,stoneSlot=bag,slot end
                end
            end
        end
    end
    appendLine(table.concat({'HS', tostring(hearthMap),
        tostring(hearthCd), safe(bindName, 64),stoneBag,stoneSlot}, '\t'))
    end
    -- END HEARTHSTONE TELEMETRY
    -- Fast, observable Fireball input. Never guess an action-bar slot:
    -- export a digit key ONLY when its bound button actually holds the
    -- Fireball spell (not a macro or unrelated action). Cast timing is
    -- measured from UnitCastingInfo, not projectile impact guesses.
    local fireballKey = '-'
    local fireballName = GetSpellInfo and GetSpellInfo(133)
    if fireballName and GetActionInfo and page > 0 then
        for button = 1, 10 do
            local actionIndex = page > 1 and ((page-1)*12+button) or button
            local kind, rawId = GetActionInfo(actionIndex)
            if kind == 'spell' and slotHasDigitBinding(button) then
                local spellId, name = resolveActionSpell(actionIndex, rawId)
                if spellId and spellId > 0 and name == fireballName then
                    fireballKey = button == 10 and '0' or tostring(button)
                    break
                end
            end
        end
    end
    local remaining = -1
    if UnitCastingInfo then
        local castName, _, _, _, startTime, endTime =
            UnitCastingInfo('player')
        if castName == fireballName and type(endTime) == 'number' then
            remaining = math.max(0, math.min(20000,
                math.floor(endTime - GetTime() * 1000)))
        end
    end
    appendLine(table.concat({'F', fireballKey, tostring(remaining)}, '\t'))
    local lootCount = 0
    if LootFrame and LootFrame:IsShown() and GetNumLootItems then
        lootCount = math.min(GetNumLootItems() or 0, 16)
    end
    appendLine(table.concat({'L', tostring(lootCount),
        (LootFrame and LootFrame:IsShown()) and '1' or '0'}, '\t'))
    -- Read-only NPC dialogue state. GetQuestID() reads the open quest frame,
    -- not the quest log; 0 means the client did not expose a quest ID.
    local dialog = 'none'
    if QuestFrame and QuestFrame:IsShown() then
        if QuestFrameDetailPanel and QuestFrameDetailPanel:IsShown() then
            dialog = 'detail'
        elseif QuestFrameProgressPanel and QuestFrameProgressPanel:IsShown() then
            dialog = 'progress'
        elseif QuestFrameRewardPanel and QuestFrameRewardPanel:IsShown() then
            dialog = 'reward'
        elseif QuestFrameGreetingPanel and QuestFrameGreetingPanel:IsShown() then
            dialog = 'greeting'
        end
    elseif GossipFrame and GossipFrame:IsShown() then
        dialog = 'gossip'
    end
    local dialogQuestID = 0
    if (dialog == 'detail' or dialog == 'progress' or dialog == 'reward') and GetQuestID then
        dialogQuestID = tonumber(GetQuestID()) or 0
    end
    -- On some WotLK 3.3.5 clients GetQuestID() returns 0 while the quest
    -- detail frame is visible. GetTitleText() is supplied by the original
    -- QuestFrame UI and identifies the displayed quest by its visible title.
    -- Only include the title when a quest panel is actually visible; never
    -- reuse stale text outside a quest frame.
    local dialogQuestTitle = ''
    if (dialog == 'detail' or dialog == 'progress' or dialog == 'reward') and GetTitleText then
        dialogQuestTitle = safe(GetTitleText(), 100)
    end
    -- Use the *currently shown* quest panel's text only if the client API
    -- does not supply a title. Do not reuse stale text from an invisible panel.
    if dialogQuestTitle == '' and dialog == 'progress' and QuestProgressTitleText
            and QuestProgressTitleText:IsShown() then
        dialogQuestTitle = safe(QuestProgressTitleText:GetText(), 100)
    elseif dialogQuestTitle == '' and (dialog == 'detail' or dialog == 'reward')
            and QuestInfoTitleHeader and QuestInfoTitleHeader:IsShown() then
        dialogQuestTitle = safe(QuestInfoTitleHeader:GetText(), 100)
    end
    local rewardChoices, moneyRequired = -1, -1
    if dialog == 'reward' then
        if GetNumQuestChoices then rewardChoices = GetNumQuestChoices() or -1 end
        if GetQuestMoneyToGet then moneyRequired = GetQuestMoneyToGet() or 0 end
    end
    appendLine(table.concat({'I', dialog, tostring(dialogQuestID), dialogQuestTitle,
        tostring(rewardChoices), tostring(moneyRequired)}, '\t'))
    -- Gossip service options are distinct from available/active quest titles.
    -- 3.3.5a GetGossipOptions returns alternating (text, type) values.
    -- Export a COMPLETE numbered list only if it fits; Python must not
    -- guess that the first option is always training or merchant service.
    if dialog == 'gossip' and GetNumGossipOptions and GetGossipOptions then
        local count = GetNumGossipOptions() or 0
        if count >= 0 and count <= 32 then
            local pairValues = {GetGossipOptions()}
            local rows = {}
            local valid = true
            for i = 1, count do
                local name = pairValues[2*i - 1]
                local kind = pairValues[2*i]
                if type(name) ~= 'string' or name == '' or
                        type(kind) ~= 'string' or kind == '' then
                    valid = false
                    break
                end
                table.insert(rows, table.concat({'H', tostring(i),
                    safe(kind, 24), safe(name, 90)}, '\t'))
            end
            local needed = 7
            for _, row in ipairs(rows) do
                needed = needed + string.len(row) + 1
            end
            if valid and payloadBytes + needed <= CAPACITY - 20 then
                appendLine(table.concat({'K', tostring(count)}, '\t'))
                for _, row in ipairs(rows) do appendLine(row) end
            end
        end
    end
    -- Read actual reward options from the visible quest panel, rather than
    -- assuming quest IDs have the same items/order on every server. GetItemInfo
    -- may be uncached: report an unknown slot/level and let Python fail closed.
    if dialog == 'reward' and rewardChoices and rewardChoices > 0 and
            rewardChoices <= 12 and GetQuestItemInfo then
        for i = 1, rewardChoices do
            local ok, name, texture, quantity, quality, usable = pcall(GetQuestItemInfo, 'choice', i)
            if not ok then name, usable, quantity = nil, nil, nil end
            local link = GetQuestItemLink and GetQuestItemLink('choice', i) or nil
            local itemId = link and tonumber(string.match(link, 'item:(%d+)')) or 0
            local itemLevel, equipSlot, vendorPrice = -1, '', -1
            if link and GetItemInfo then
                local cached, _, _, _, level, _, _, _, _, slot, _, price =
                    pcall(GetItemInfo, link)
                if cached then
                    itemLevel = tonumber(level) or -1
                    equipSlot = safe(slot, 32)
                    vendorPrice = tonumber(price) or -1
                end
            end
            local usableFlag = usable == nil and '-1' or (usable and '1' or '0')
            if not appendLine(table.concat({'R', tostring(i), safe(name, 80),
                usableFlag, equipSlot, tostring(itemLevel), tostring(itemId),
                tostring(vendorPrice), tostring(math.max(1, tonumber(quantity) or 1))}, '\t')) then
                break
            end
        end
    end
    -- Find the exact on-screen button associated with each *active* quest.
    -- GossipTitleButtonN's frame N is NOT the same as its GetID(): available
    -- quests appear first, so a quest with active index 1 may be button 3.
    -- The frame is the one a human actually clicks. 0 = no unique visible match.
    local function activeButton(source, questIndex)
        local number = 0
        for i = 1, 32 do
            local button = _G[(source == 'gossip' and 'GossipTitleButton' or 'QuestTitleButton') .. i]
            if button and button:IsShown() and button:GetID() == questIndex and
                    ((source == 'gossip' and button.type == 'Active') or
                     (source == 'greeting' and button.isActive == 1)) then
                if number ~= 0 then return 0 end
                number = i
            end
        end
        return number
    end
    -- Active quest-list entries are different from the quest progress/reward
    -- panel. The 3.3.5a GossipFrame API returns four fields per active quest:
    -- title, level, isLowLevel, isComplete. QuestFrameGreetingPanel uses
    -- GetActiveTitle(i) -> title, isComplete. Report only active quest entries;
    -- never choose a quest from the available/new quest list by accident.
    if dialog == 'gossip' and GetNumGossipActiveQuests and GetGossipActiveQuests then
        local count = math.min(GetNumGossipActiveQuests() or 0, 32)
        local options = {GetGossipActiveQuests()}
        for i = 1, count do
            local title = options[(i - 1) * 4 + 1]
            local isComplete = options[(i - 1) * 4 + 4]
            if title then
                appendLine(table.concat({'A', 'gossip', tostring(i),
                    isComplete and '1' or '0', safe(title, 100),
                    tostring(activeButton('gossip', i))}, '\t'))
            end
        end
    elseif dialog == 'greeting' and GetNumActiveQuests and GetActiveTitle then
        local count = math.min(GetNumActiveQuests() or 0, 32)
        for i = 1, count do
            local title, isComplete = GetActiveTitle(i)
            if title then
                appendLine(table.concat({'A', 'greeting', tostring(i),
                    isComplete and '1' or '0', safe(title, 100),
                    tostring(activeButton('greeting', i))}, '\t'))
            end
        end
    end
    -- Available quests are separate from active turn-ins, and may share
    -- the same NPC. The actual on-screen button ID avoids indexing errors.
    local function availableButton(source, questIndex)
        local number = 0
        for n = 1, 32 do
            local button = _G[(source == 'gossip' and 'GossipTitleButton' or 'QuestTitleButton') .. n]
            if button and button:IsShown() and button:GetID() == questIndex and
                    ((source == 'gossip' and button.type == 'Available') or
                     (source == 'greeting' and button.isActive == 0)) then
                if number ~= 0 then return 0 end
                number = n
            end
        end
        return number
    end
    if dialog == 'gossip' and GetNumGossipAvailableQuests and GetGossipAvailableQuests then
        local count = math.min(GetNumGossipAvailableQuests() or 0, 32)
        local options = {GetGossipAvailableQuests()}
        for i = 1, count do
            local title = options[(i - 1) * 5 + 1]
            if title then
                appendLine(table.concat({'V', 'gossip', tostring(i), safe(title, 100),
                    tostring(availableButton('gossip', i))}, '\t'))
            end
        end
    elseif dialog == 'greeting' and GetNumAvailableQuests and GetAvailableTitle then
        local count = math.min(GetNumAvailableQuests() or 0, 32)
        for i = 1, count do
            local title = GetAvailableTitle(i)
            if title then
                appendLine(table.concat({'V', 'greeting', tostring(i), safe(title, 100),
                    tostring(availableButton('greeting', i))}, '\t'))
            end
        end
    end
    -- Publish the complete current journal before historical completion flags.
    local entries = GetNumQuestLogEntries() or 0
    for i = 1, entries do
        local title, level, _, _, isHeader, _, isComplete, _, questID = GetQuestLogTitle(i)
        if not isHeader and questID and questID > 0 then
            recentlyObservedQuestIds[questID] = true
            local qid = tostring(questID)
            local complete = (isComplete == 1) and '1' or '0'
            if not appendLine(table.concat({'Q', qid, tostring(level or 0), complete,
                safe(title, 70)}, '\t')) then break end
            local objectiveCount = GetNumQuestLeaderBoards(i) or 0
            for j = 1, objectiveCount do
                local description, kind, finished = GetQuestLogLeaderBoard(j, i)
                if not appendLine(table.concat({'O', qid, tostring(j),
                    finished and '1' or '0', safe(kind, 20), safe(description, 90)}, '\t')) then
                    break
                end
            end
        end
    end
    -- Distinguish an empty list from an incomplete/filtered trainer scan.
    -- N = class trainer frame; N2 = generic (profession) trainer frame.
    local trainerFrameKind = 0
    if ClassTrainerFrame and ClassTrainerFrame:IsShown() then trainerFrameKind = 1
    elseif TrainerFrame and TrainerFrame:IsShown() then trainerFrameKind = 2 end
    if trainerFrameKind > 0 and
            GetNumTrainerServices and GetTrainerServiceInfo then
        local services,audit = trainerServiceRows()
        local function header(count)
            return table.concat({trainerFrameKind==2 and 'N2' or 'N','1',
                tostring(count),unpack(audit)}, '\t')
        end
        local needed = string.len(header(#services))+1
        for _, row in ipairs(services) do needed = needed+string.len(row)+1 end
        if #services<=120 and payloadBytes+needed <= CAPACITY-20 then
            appendLine(header(#services))
            for _, row in ipairs(services) do appendLine(row) end
        else
            -- Keep window visibility and counts even when the rows don't fit.
            audit[9]=0
            appendLine(header(0))
        end
    end
    -- Completed quest history is intentionally profile-agnostic: emit observed
    -- server flags and recent journal IDs, not hard-coded quest 363.
    local completionStates = {}
    if completionCache then
        for id, done in pairs(completionCache) do
            if type(id) == 'number' and id > 0 and (done == true or done == 1) then
                completionStates[id] = 1
            end
        end
    end
    if IsQuestFlaggedCompleted then
        for id in pairs(recentlyObservedQuestIds) do
            local ok, done = pcall(IsQuestFlaggedCompleted, id)
            if ok and done ~= nil then
                if done == true or done == 1 then completionStates[id] = 1
                elseif completionStates[id] ~= 1 then completionStates[id] = 0 end
            end
        end
    end
    local completedIds = {}
    for id in pairs(completionStates) do table.insert(completedIds, id) end
    table.sort(completedIds)
    -- Bound the historical flag block. At early levels all history fits; on
    -- longer characters we prioritize recently seen quests first.
    local emitted = {}
    local recentIds = {}
    for id in pairs(recentlyObservedQuestIds) do table.insert(recentIds,id) end
    table.sort(recentIds)
    local count = 0
    for _, id in ipairs(recentIds) do
        if completionStates[id] ~= nil and count < 100 then
            appendLine(table.concat({'C', tostring(id), tostring(completionStates[id])}, '\t'))
            emitted[id] = true
            count = count + 1
        end
    end
    for _, id in ipairs(completedIds) do
        if not emitted[id] and count < 100 then
            local row = table.concat({'C', tostring(id), tostring(completionStates[id])}, '\t')
            if payloadBytes + string.len(row) + 1 > CAPACITY - 20 then break end
            appendLine(row)
            count = count + 1
        end
    end
    -- Optional bounded inventory scan for Mage cloth and main-hand upgrades. No equipment
    -- changes are made by this addon. Do not truncate core quest telemetry when
    -- the inventory has too many records: Z=0 disables automatic gear actions.
    local armorSlots = {
        INVTYPE_HEAD=1, INVTYPE_SHOULDER=3, INVTYPE_CHEST=5,
        INVTYPE_ROBE=5, INVTYPE_WAIST=6, INVTYPE_LEGS=7,
        INVTYPE_FEET=8, INVTYPE_WRIST=9, INVTYPE_HAND=10,
        INVTYPE_CLOAK=15
    }
    local mainLink = GetInventoryItemLink and GetInventoryItemLink('player',16)
    local offLink = GetInventoryItemLink and GetInventoryItemLink('player',17)
    local mainSubtype = nil
    if mainLink then
        local _,_,_,_,_,_,sub = GetItemInfo(mainLink)
        mainSubtype = sub
    end
    local weaponSkills = {Staves='Staves', Daggers='Daggers', Swords='Swords', ['One-Handed Swords']='Swords'}
    local function hasWeaponSkill(subtype)
        if mainSubtype == subtype then return true end
        local wanted = weaponSkills[subtype]
        if not wanted then return false end
        if GetNumSkillLines and GetSkillLineInfo then
            for i=1,GetNumSkillLines() do
                local name,header,_,rank = GetSkillLineInfo(i)
                if not header and name==wanted and (tonumber(rank) or 0)>0 then return true end
            end
        end
        local index = resolveSpellbook(wanted)
        return index and index>0
    end
    local function armorInfo(link)
        if not link or not GetItemInfo then return nil, false end
        local name, _, _, level, req, category, subtype, _, equip =
            GetItemInfo(link)
        if not name then return nil, true end
        local weapon = category=='Weapon' and weaponSkills[subtype] and
            (equip=='INVTYPE_WEAPON' or equip=='INVTYPE_WEAPONMAINHAND' or equip=='INVTYPE_2HWEAPON')
        if not weapon and (category ~= 'Armor' or subtype ~= 'Cloth' or not armorSlots[equip]) then
            return nil, false
        end
        local id = tonumber(string.match(link, 'item:(%d+)')) or 0
        if id < 1 then return nil, true end
        local stats = GetItemStats and GetItemStats(link) or {}
        if type(stats) ~= 'table' then stats = {} end
        -- Weight Mage primary attributes. Item level is only a tie-breaker.
        local score = math.floor(
            20*(stats.ITEM_MOD_SPELL_POWER_SHORT or 0) +
            10*(stats.ITEM_MOD_INTELLECT_SHORT or 0) +
            5*(stats.ITEM_MOD_SPIRIT_SHORT or 0) +
            3*(stats.ITEM_MOD_STAMINA_SHORT or 0) +
            6*(stats.ITEM_MOD_SPELL_HASTE_RATING_SHORT or 0) +
            6*(stats.ITEM_MOD_SPELL_CRIT_RATING_SHORT or 0) + 0.5)
        -- Human-readable caster stat list for the Python side to narrate
        -- the worn-vs-found comparison; only non-zero scored stats.
        local shown = {}
        local function pushStat(token, value)
            value = tonumber(value) or 0
            if value ~= 0 then table.insert(shown, token .. tostring(value)) end
        end
        pushStat('SPD', stats.ITEM_MOD_SPELL_POWER_SHORT)
        pushStat('INT', stats.ITEM_MOD_INTELLECT_SHORT)
        pushStat('SPI', stats.ITEM_MOD_SPIRIT_SHORT)
        pushStat('STA', stats.ITEM_MOD_STAMINA_SHORT)
        pushStat('HST', stats.ITEM_MOD_SPELL_HASTE_RATING_SHORT)
        pushStat('CRT', stats.ITEM_MOD_SPELL_CRIT_RATING_SHORT)
        local canEquip = IsEquippableItem and IsEquippableItem(link) and 1 or 0
        if weapon and (not hasWeaponSkill(subtype) or offLink) then canEquip=0 end
        return {id=id, name=safe(name, 55), ilvl=tonumber(level) or -1,
                req=tonumber(req) or -1, inv=weapon and 16 or armorSlots[equip],
                score=score, allowed=canEquip,
                statstr=safe(table.concat(shown, ','), 96)}, false
    end
    local rows = {}
    local gearComplete = 1
    for slot = 1, 19 do
        local link = GetInventoryItemLink and GetInventoryItemLink('player', slot)
        if link then
            local gear, unknown = armorInfo(link)
            if unknown then gearComplete = 0 end
            if gear and gear.inv == slot then
                table.insert(rows, table.concat({'W', tostring(slot),
                    tostring(gear.id), tostring(gear.ilvl),
                    tostring(gear.score), gear.name, gear.statstr}, '\t'))
            end
        end
    end
    local found = 0
    for bag = 0, 4 do
        for slot = 1, GetContainerNumSlots(bag) or 0 do
            local link = GetContainerItemLink(bag, slot)
            if link then
                local item, unknown = armorInfo(link)
                if unknown then gearComplete = 0 end
                if item then
                    found = found + 1
                    if found <= 20 then
                        table.insert(rows, table.concat({'U', tostring(bag),
                            tostring(slot), tostring(item.id), tostring(item.inv),
                            tostring(item.ilvl), tostring(item.req),
                            tostring(item.score), tostring(item.allowed),
                            item.name, item.statstr}, '\t'))
                    else
                        gearComplete = 0
                    end
                end
            end
        end
    end
    local mainGear = mainLink and armorInfo(mainLink) or nil
    local weaponSafe = not offLink and (not mainLink or (mainGear and mainGear.inv==16))
    -- Report only an unambiguous enabled equipment-binding confirmation.
    -- -1 means a visible dialog that cannot be safely attributed to equip.
    local bindPopup = 0
    for i = 1, (STATICPOPUP_NUMDIALOGS or 4) do
        local popup = _G['StaticPopup' .. i]
        local button = _G['StaticPopup' .. i .. 'Button1']
        if popup and popup:IsShown() then
            if bindPopup == 0 and i <= 4 and button and button:IsEnabled() and
                    (popup.which == 'EQUIP_BIND' or popup.which == 'AUTOEQUIP_BIND') then
                bindPopup = i
            else
                bindPopup = -1
            end
        end
    end
    local bytes = 16
    for _, row in ipairs(rows) do bytes = bytes + string.len(row) + 1 end
    if gearComplete == 1 and payloadBytes + bytes <= CAPACITY - 20 then
        for _, row in ipairs(rows) do appendLine(row) end
        appendLine('Z\t1')
        appendLine('WG\t' .. (weaponSafe and '1' or '0') .. '\t' .. tostring(bindPopup))
    elseif payloadBytes + 4 <= CAPACITY - 20 then
        appendLine('Z\t0')
    end
    -- Compact, optional bag capacity snapshot. Never guess bag size from
    -- GetItemInfo's stack limit, and never treat specialty bags as upgrades.
    if not (MerchantFrame and MerchantFrame:IsShown()) and
            GetItemFamily and GetCursorInfo and not GetCursorInfo() and
            GetContainerItemLink and GetInventoryItemLink and GetItemInfo then
        local bagRows,candidates={},{}
        local complete=true
        for bag=1,4 do
            local link=GetInventoryItemLink('player',19+bag)
            local id=link and tonumber(string.match(link,'item:(%d+)')) or 0
            local size=GetContainerNumSlots(bag) or 0
            local family=0
            if link then family=GetItemFamily(link) end
            if (id==0)~=(size==0) or family==nil then complete=false end
            table.insert(bagRows,table.concat({'BE',bag,id,size,family or 0},'\t'))
        end
        for bag=0,4 do
            for slot=1,(GetContainerNumSlots(bag) or 0) do
                local link=GetContainerItemLink(bag,slot)
                if link then
                    local name,_,_,_,required,_,_,_,equipLoc=GetItemInfo(link)
                    local _,_,locked=GetContainerItemInfo(bag,slot)
                    if not name or not equipLoc then
                        complete=false
                    elseif equipLoc=='INVTYPE_BAG' and GetItemFamily(link)==0 and
                            not locked and (required or 0)<=UnitLevel('player') then
                        local id=tonumber(string.match(link,'item:(%d+)'))
                        local size=observedBagSize(link)
                        if id and size then
                            table.insert(candidates,table.concat({'BC',bag,slot,id,size},'\t'))
                        else
                            complete=false
                        end
                    end
                end
            end
        end
        local needed=12
        for _,row in ipairs(bagRows) do needed=needed+string.len(row)+1 end
        for _,row in ipairs(candidates) do needed=needed+string.len(row)+1 end
        if complete and #candidates<=64 and payloadBytes+needed<=CAPACITY-20 then
            appendLine('BG\t'..#candidates)
            for _,row in ipairs(bagRows) do appendLine(row) end
            for _,row in ipairs(candidates) do appendLine(row) end
        end
    end
    -- Merchant sales candidates are read only. Never emit bags, active quest
    -- items, soulbound equipment on the character, or item classes unknown to
    -- this 3.3.5 client. Never call UseContainerItem inside the addon.
    -- The Python controller verifies full frames twice, then right-clicks
    -- only one selected, verified slot and checks sale results.
    -- Quest starters may not have the active quest-item flag.
    if GetContainerItemQuestInfo and GetContainerItemLink then
        for bag=0,4 do
            for slot=1,(GetContainerNumSlots(bag) or 0) do
                local link=GetContainerItemLink(bag,slot)
                local id=link and tonumber(string.match(link,'item:(%d+)'))
                if id then
                    local _,questID,active=GetContainerItemQuestInfo(bag,slot)
                    if tonumber(questID) and tonumber(questID)>0 then
                        local _,_,locked=GetContainerItemInfo(bag,slot)
                        local row=table.concat({'IQ',bag,slot,id,questID,
                            active and 1 or 0,locked and 1 or 0},'\t')
                        if payloadBytes+string.len(row)+1<=CAPACITY-20 then
                            appendLine(row)
                        end
                    end
                end
            end
        end
    end
    -- BEGIN MERCHANT CANDIDATE BATCH
    do
        local merchantVisible = MerchantFrame and MerchantFrame:IsShown()
        local rows = {}
        -- The buyback tab can ignore right-click sales; require the normal
        -- merchant sell tab and a quest-item API before authorizing sales.
        local saleScanComplete = (
            GetContainerItemQuestInfo and
            (not merchantVisible or not MerchantFrame.selectedTab or MerchantFrame.selectedTab == 1)
            ) and 1 or 0
        local equipTypes = {
            INVTYPE_HEAD=1, INVTYPE_NECK=1, INVTYPE_SHOULDER=1,
            INVTYPE_BODY=1, INVTYPE_CHEST=1, INVTYPE_ROBE=1,
            INVTYPE_WAIST=1, INVTYPE_LEGS=1, INVTYPE_FEET=1,
            INVTYPE_WRIST=1, INVTYPE_HAND=1, INVTYPE_FINGER=1,
            INVTYPE_TRINKET=1, INVTYPE_CLOAK=1,
            INVTYPE_WEAPON=1, INVTYPE_2HWEAPON=1,
            INVTYPE_WEAPONMAINHAND=1, INVTYPE_WEAPONOFFHAND=1,
            INVTYPE_SHIELD=1, INVTYPE_HOLDABLE=1, INVTYPE_RANGED=1,
            INVTYPE_RANGEDRIGHT=1, INVTYPE_THROWN=1, INVTYPE_RELIC=1
        }
        if saleScanComplete == 1 then
            for bag = 0, 4 do
                for slot = 1, (GetContainerNumSlots(bag) or 0) do
                    local link = GetContainerItemLink(bag, slot)
                    if link then
                        local _, qty, locked = GetContainerItemInfo(bag, slot)
                        local id = tonumber(string.match(link, 'item:(%d+)'))
                        local name, _, quality, _, _, itemType, subtype,
                            _, equipLoc, _, price = GetItemInfo(link)
                        local isQuest, startsQuest = GetContainerItemQuestInfo(bag, slot)
                        -- Uncached item metadata must not authorize a sale.
                        if not (id and qty and quality and price and itemType
                                and equipLoc and name) then
                            -- During a live sale, omit only this unresolved slot.
                            -- Outside the merchant, require a full inventory scan
                            -- for resale estimates and training decisions.
                            if not merchantVisible then saleScanComplete = 0 end
                        elseif (not isQuest and not (tonumber(startsQuest) and tonumber(startsQuest)>0) and itemType ~= ITEM_CLASS_QUEST and itemType~='Quest'
                                and itemType~='Container' and itemType~='Key' and id~=6948
                                -- Ordinary white food/drink may be sold too.
                                -- Python independently protects healing/mana potions.
                                and (itemType~='Consumable' or bandageRanks[id] or id==3434 or
                                     (quality==1 and subtype and subtype~='Bandage'))
                                and not locked and price > 0 and
                                -- Preserve Mage-compatible equipment we do not score yet.
                                not (equipLoc=='INVTYPE_HOLDABLE' or equipLoc=='INVTYPE_FINGER' or
                                     equipLoc=='INVTYPE_NECK' or equipLoc=='INVTYPE_TRINKET' or
                                     (itemType=='Weapon' and (subtype=='Wands' or
                                       (weaponSkills[subtype] and equipLoc=='INVTYPE_WEAPONOFFHAND')))) and
                                (quality == 0 or
                                 (quality <= 2 and equipTypes[equipLoc]) or
                                 (quality == 2 and itemType=='Recipe' and equipLoc=='') or
                                 (quality == 1 and equipLoc==''))) then
                            table.insert(rows, table.concat({
                                'D', tostring(bag), tostring(slot),
                                tostring(id), tostring(qty), tostring(quality),
                                tostring(price), '0', tostring(locked and 1 or 0),
                                safe((quality==2 and itemType=='Recipe' and equipLoc=='') and 'VENDOR_RECIPE' or
                                     ((quality==1 and equipLoc=='') and 'VENDOR_JUNK' or equipLoc), 27)}, '\t'))
                        end
                    end
                end
            end
        end
        -- A live merchant frame can publish a deterministic bounded batch.
        -- Every emitted row has complete metadata and has passed the original
        -- exclusions; omitted rows confer no permission to sell. M=1 means
        -- the announced candidate batch is complete, not that all bags are
        -- resolved. Off-merchant cash estimates still require the full scan.
        local batch = {}
        local needed = 12
        for _, row in ipairs(rows) do
            local cost = string.len(row) + 1
            if #batch >= 64 or payloadBytes + needed + cost > CAPACITY - 20 then
                if not merchantVisible or #batch == 0 then saleScanComplete = 0 end
                break
            end
            table.insert(batch, row)
            needed = needed + cost
        end
        if payloadBytes + needed > CAPACITY - 20 then saleScanComplete = 0 end
        rows = batch
        if saleScanComplete == 1 then
            appendLine(table.concat({'M','1',tostring(#rows),merchantVisible and '1' or '0'}, '\t'))
            for _, row in ipairs(rows) do appendLine(row) end
        else
            if payloadBytes + 10 <= CAPACITY - 20 then
                appendLine('M\t0\t0\t' .. (merchantVisible and '1' or '0'))
            end
        end
    end
    -- END MERCHANT CANDIDATE BATCH
    -- Optional talent/cast/aura records follow the priority quest data.
    -- One controller-requested talent, resolved by *name* to the real
    -- tree/index on this 3.3.5a client. The addon NEVER spends points.
    if observedTalentName ~= '' and GetNumTalentTabs and
            GetNumTalents and GetTalentInfo then
        local found = false
        for tree = 1, GetNumTalentTabs() do
            for index = 1, GetNumTalents(tree) do
                local name, _, _, _, rank, maximum, _, learnable =
                    GetTalentInfo(tree,index)
                if name == observedTalentName and type(rank) == 'number' and
                        type(maximum) == 'number' and maximum > 0 then
                    local can = learnable == nil and -1 or (learnable and 1 or 0)
                    local row = table.concat({'TL',tostring(tree),
                        tostring(index),tostring(rank),tostring(maximum),
                        tostring(can),safe(name,48)}, '\t')
                    if payloadBytes + string.len(row) + 1 <= CAPACITY - 20 then
                        appendLine(row)
                    end
                    found = true
                    break
                end
            end
            if found then break end
        end
    end
    -- Generic cast and aura state, shared by all combat classes. These
    -- are observations only; the controller performs class-specific policy.
    local castName, _, _, _, _, castEnd = UnitCastingInfo('player')
    if type(castName) == 'string' and type(castEnd) == 'number' then
        local ms = math.max(0, math.min(20000, math.floor(castEnd-GetTime()*1000)))
        local record = table.concat({'CT', safe(castName,44),tostring(ms)}, '\t')
        if payloadBytes + string.len(record) + 1 <= CAPACITY - 20 then
            appendLine(record)
        end
    end
    for _, aura in ipairs({{'player','AP',UnitBuff}, {'target','AT',UnitDebuff}}) do
        if aura[3] and UnitExists(aura[1]) then
            for index = 1, 12 do
                local name = aura[3](aura[1], index)
                if not name then break end
                local record = table.concat({aura[2],safe(name,44)}, '\t')
                if payloadBytes + string.len(record) + 1 <= CAPACITY - 20 then
                    appendLine(record)
                end
            end
        end
    end
    if isTruncated then table.insert(lines, 'E\tTRUNCATED') end
    return table.concat(lines, '\n') .. '\n'
end

local sequence = 0
local function publish()
    local ok, data = pcall(tickData)
    if not ok then
        data = 'E\tLUA_ERROR\t' .. safe(data, 80) .. '\n'
    end
    if string.len(data) > CAPACITY then data = 'E\tPAYLOAD_TOO_LONG\n' end
    local length = string.len(data)
    local checksum = 0
    for i = 1, length do
        checksum = (checksum + i * string.byte(data, i)) % 65536
    end
    sequence = (sequence + 1) % 256
    for i = 1, 4 do setPixel(i, unpack(MAGIC[i])) end
    setPixel(5, 3, length % 256, math.floor(length / 256))
    setPixel(6, sequence, checksum % 256, math.floor(checksum / 256))
    local index = 7
    for i = 1, length, 3 do
        setPixel(index, string.byte(data, i) or 0,
            string.byte(data, i + 1) or 0, string.byte(data, i + 2) or 0)
        index = index + 1
    end
    -- Clear unused cells so old payload cannot be misinterpreted as current data.
    while index <= COLS * ROWS do
        setPixel(index, 0, 0, 0)
        index = index + 1
    end
end

local elapsedTime = 0
canvas:SetScript('OnUpdate', function(_, elapsed)
    elapsedTime = elapsedTime + elapsed
    -- Faster verified target/cast observations without changing WoW spell timing.
    if elapsedTime < 0.15 then return end
    elapsedTime = 0
    publish()
end)

-- Explicit read-only audit of ALL occupied bag slots, including those
-- intentionally omitted from the sale-candidate telemetry.
local function auditVendorSlot(bag, slot)
    local link = GetContainerItemLink(bag, slot)
    if not link then return end
    local _, qty, locked = GetContainerItemInfo(bag, slot)
    local name, _, quality, _, _, itemType, subtype, _, equipLoc, _, price = GetItemInfo(link)
    local quest = GetContainerItemQuestInfo and GetContainerItemQuestInfo(bag, slot)
    -- Plain strings avoid client-specific formatting and hyperlink parsing.
    local itemId = string.match(link, 'item:(%d+)') or '?'
    local message = tostring(bag)..'/'..tostring(slot)..' '..tostring(name or 'Uncached item')
        ..' (#'..itemId..') x'..tostring(qty or '?')
        ..' | quality '..tostring(quality or '?')
        ..' | '..tostring(itemType or '?')..'/'..tostring(subtype or '?')
        ..' '..tostring(equipLoc or '')..' | '..tostring(price or '?')..'c each'
        ..' | quest '..(quest and 'yes' or (GetContainerItemQuestInfo and 'no' or 'unknown'))
        ..(locked and ' | locked' or '')
    DEFAULT_CHAT_FRAME:AddMessage(message)
end

local function auditVendorBags()
    DEFAULT_CHAT_FRAME:AddMessage('WotLKBuddy bag audit: all occupied slots (read-only)')
    for bag=0,4 do
        for slot=1,(GetContainerNumSlots(bag) or 0) do
            local ok, err = pcall(auditVendorSlot, bag, slot)
            if not ok then
                DEFAULT_CHAT_FRAME:AddMessage('Bag '..tostring(bag)..' slot '..tostring(slot)..': audit error '..tostring(err))
            end
        end
    end
end

SLASH_WOTLKBUDDY1 = '/wbt'
SlashCmdList['WOTLKBUDDY'] = function(msg)
    if msg == 'hide' then
        canvas:Hide()
        DEFAULT_CHAT_FRAME:AddMessage('WotLKBuddy telemetry hidden (/wbt show to resume).')
    elseif msg == 'show' then
        canvas:Show()
        DEFAULT_CHAT_FRAME:AddMessage('WotLKBuddy telemetry visible.')
    elseif msg == 'vendor' then
        auditVendorBags()
    else
        DEFAULT_CHAT_FRAME:AddMessage('WotLKBuddy telemetry: /wbt show, /wbt hide, or /wbt vendor')
    end
end

-- Native WoW Goal/Action heads-up display. Unlike an external Tk window,
-- this remains visible in exclusive-fullscreen WoW and is independent of the
-- RGB telemetry canvas. Python sets only an integer journal quest ID and a
-- bounded fixed phase using allowlisted slash commands. Live action text
-- (combat, loot, walking, casting) comes from the game itself.
local statusFrame = CreateFrame('Frame', 'WotLKBuddyStatusHUD', UIParent)
statusFrame:SetWidth(370)
statusFrame:SetHeight(105)
statusFrame:ClearAllPoints()
-- Anchor below the RGB telemetry grid near the top center-right.
-- Relative anchoring follows the grid across UI scales and resolutions,
-- leaving the upper-left player/party portrait area unobstructed.
statusFrame:SetPoint('TOP', canvas, 'BOTTOM', 0, -10)
statusFrame:SetFrameStrata('HIGH')
statusFrame:EnableMouse(false)
statusFrame:SetBackdrop({bgFile='Interface\\Buttons\\WHITE8X8'})
statusFrame:SetBackdropColor(0.04, 0.06, 0.10, 0.88)
local goalText = statusFrame:CreateFontString(nil, 'OVERLAY', 'GameFontNormal')
goalText:SetPoint('TOPLEFT', statusFrame, 'TOPLEFT', 9, -9)
goalText:SetWidth(352)
goalText:SetJustifyH('LEFT')
local actionText = statusFrame:CreateFontString(nil, 'OVERLAY', 'GameFontHighlightSmall')
actionText:SetPoint('TOPLEFT', goalText, 'BOTTOMLEFT', 0, -7)
actionText:SetWidth(352)
actionText:SetJustifyH('LEFT')

local destinationText = statusFrame:CreateFontString(nil,'OVERLAY','GameFontHighlightSmall')
destinationText:SetPoint('TOPLEFT',actionText,'BOTTOMLEFT',0,-4)
destinationText:SetWidth(352)
destinationText:SetJustifyH('LEFT')
destinationText:SetText('')
SLASH_WOTLKBUDDYCOORDS1='/wbtcoords'
SlashCmdList['WOTLKBUDDYCOORDS']=function(msg)
    local x,y,z,d=string.match(msg or '', '^(-?%d+) (-?%d+) (-?%d+) (%d+)$')
    if not x then x,y,z=string.match(msg or '', '^(-?%d+) (-?%d+) (-?%d+)$') end
    x,y,z,d=tonumber(x),tonumber(y),tonumber(z),tonumber(d)
    if x and y and z and math.abs(x)<=100000 and math.abs(y)<=100000 and math.abs(z)<=100000 and (not d or d<=999999) then
        if d then
            destinationText:SetText(string.format('Destination XYZ: %d, %d, %d (%d yd)',x,y,z,d))
        else
            destinationText:SetText(string.format('Destination XYZ: %d, %d, %d',x,y,z))
        end
    end
end

-- Explicit native bag operation, separate from the telemetry publisher.
SLASH_WOTLKBUDDYBAG1='/wbtbag'
SlashCmdList['WOTLKBUDDYBAG']=function(msg)
    local src,slot,id,bag,old=string.match(msg or '', '^(%d+) (%d+) (%d+) (%d+) (%d+)$')
    src,slot,id,bag,old=tonumber(src),tonumber(slot),tonumber(id),tonumber(bag),tonumber(old)
    if not src or src>4 or not bag or bag<1 or bag>4 or src==bag or
            not slot or slot<1 or slot>36 or not id or id<1 or id>99999999 or
            not old or old>99999999 then return end
    if not GetCursorInfo or GetCursorInfo() or UnitAffectingCombat('player') or
            (InCombatLockdown and InCombatLockdown()) or UnitIsDeadOrGhost('player') then return end
    if not PickupContainerItem or not PickupInventoryItem or not ClearCursor then return end
    local link=GetContainerItemLink(src,slot)
    local equipped=GetInventoryItemLink('player',19+bag)
    local actual=link and tonumber(string.match(link,'item:(%d+)'))
    local oldId=equipped and tonumber(string.match(equipped,'item:(%d+)')) or 0
    local _,_,locked=GetContainerItemInfo(src,slot)
    if actual~=id or oldId~=old or locked or not GetItemFamily or GetItemFamily(link)~=0 then return end
    if equipped and GetItemFamily(equipped)~=0 then return end
    local name,_,_,_,required,_,_,_,equipLoc=GetItemInfo(link)
    local capacity=observedBagSize(link)
    if not name or equipLoc~='INVTYPE_BAG' or (required or 0)>UnitLevel('player') or
            not capacity or capacity<=(GetContainerNumSlots(bag) or 0) then return end
    PickupContainerItem(src,slot)
    local kind,cursorId=GetCursorInfo()
    if kind=='item' and tonumber(cursorId)==id then
        PickupInventoryItem(19+bag)
    end
    if GetCursorInfo() then ClearCursor() end
end

local hudQuestId = 0
local hudQuestName = ''
local hudPhase = 'idle'
local hudTravelKind = ''
local hudTravelName = ''
local hudActivity = ''
-- BEGIN HUD STATIONARY WORK
-- The timer measures age of a real Python checkpoint, not process liveness.
local hudWorkKind, hudWorkDone, hudWorkTotal = '', 0, 0
local hudWorkSince, hudWorkAt = 0, 0
local workLabels = {
    routes='Searching alternate firing positions',
    patrol='Waiting for patrol changes (8 sec)',
    reclaim='Evaluating resurrection sites',
    reclaimwait='Watching for safe resurrection',
    ghostroute='Searching alternate corpse routes'
}
local workText = statusFrame:CreateFontString(nil,'OVERLAY','GameFontHighlightSmall')
workText:SetPoint('TOPLEFT',destinationText,'BOTTOMLEFT',0,-4)
workText:SetWidth(352)
workText:SetJustifyH('LEFT')
workText:SetText('')
SLASH_WOTLKBUDDYWORK1 = '/wbtwork'
SlashCmdList['WOTLKBUDDYWORK'] = function(message)
    local kind,done,total = string.match(message or '', '^(%a+) (%d+) (%d+)$')
    done,total=tonumber(done),tonumber(total)
    if not done or not total or done>9999 or total>9999 then return end
    if kind=='clear' then
        hudWorkKind=''
        workText:SetText('')
    elseif workLabels[kind] then
        if hudWorkKind~=kind then hudWorkSince=GetTime() end
        hudWorkKind,hudWorkDone,hudWorkTotal=kind,done,total
        hudWorkAt=GetTime()
        statusFrame:Show()
    end
end
local function updateWorkText()
    if hudWorkKind=='' then return end
    local age=math.max(0,math.floor(GetTime()-hudWorkAt))
    local duration=math.max(0,math.floor(GetTime()-hudWorkSince))
    local count=hudWorkTotal>0 and string.format('%d/%d | ',hudWorkDone,hudWorkTotal) or ''
    if age>=15 then
        workText:SetText(string.format('%s%d sec | No script update for %d sec',count,duration,age))
        workText:SetTextColor(1,0.65,0.25)
    else
        workText:SetText(string.format('%s%d sec | Last update %d sec ago',count,duration,age))
        workText:SetTextColor(0.6,0.9,0.6)
    end
end
-- END HUD STATIONARY WORK

-- BEGIN HUD ACTIVITY PRIORITY
local priorityText = statusFrame:CreateFontString(nil,'OVERLAY','GameFontHighlightSmall')
priorityText:SetPoint('TOPLEFT',workText,'BOTTOMLEFT',0,-4)
priorityText:SetWidth(352)
priorityText:SetJustifyH('LEFT')
priorityText:SetText('')
local priorityLabels = {
    objective='Active quest objective', delivery='Quest reward / delivery',
    pickup='Eligible quest offer', training='Due class training', firstaid='First Aid service'
}
SLASH_WOTLKBUDDYPRIORITY1='/wbtpriority'
SlashCmdList['WOTLKBUDDYPRIORITY']=function(message)
    local kind, raw = string.match(message or '', '^(%a+) (%w+)$')
    if kind=='clear' and raw=='unknown' then priorityText:SetText(''); return end
    local label=priorityLabels[kind]
    if not label then return end
    if raw=='unknown' then
        priorityText:SetText('Priority: '..label..' | distance unknown')
    elseif raw and string.match(raw,'^%d+$') and string.len(raw)<=6 then
        priorityText:SetText('Priority: '..label..' | start ~'..raw..' yd')
    else return end
    statusFrame:Show()
end
-- END HUD ACTIVITY PRIORITY

local hudLastAction = ''
local hudLastActive = 0
local phaseLabels = {
    idle='Waiting for next goal',
    hunt='Complete quest objectives',
    turnin='Turn in completed quest',
    quests='Accept available quests',
    train='Visit class trainer',
    gear='Check and equip upgrades',
    vendor='Visit merchant'
}
local function setQuestGoal(id)
    if hudQuestId ~= id then
        priorityText:SetText('')
        hudTravelKind, hudTravelName = '', ''
        hudActivity = ''
    end
    hudQuestId = id
    hudQuestName = ''
    if id > 0 and GetNumQuestLogEntries and GetQuestLogTitle then
        for i=1, GetNumQuestLogEntries() do
            local title, _, _, _, isHeader, _, _, _, qid =
                GetQuestLogTitle(i)
            if not isHeader and qid == id and type(title) == 'string' then
                hudQuestName = title
                break
            end
        end
    end
    if id > 0 and hudQuestName == '' then
        hudQuestName = 'Quest ' .. tostring(id)
    end
end
SLASH_WOTLKBUDDYGOAL1 = '/wbtgoal'
SlashCmdList['WOTLKBUDDYGOAL'] = function(message)
    local id = tonumber(message or '')
    if not id or id ~= math.floor(id) or id < 0 or id > 999999 then return end
    setQuestGoal(id)
    statusFrame:Show()
end
SLASH_WOTLKBUDDYPHASE1 = '/wbtphase'
SlashCmdList['WOTLKBUDDYPHASE'] = function(message)
    if phaseLabels[message or ''] then
        if hudPhase ~= message or message=='idle' then
            priorityText:SetText('')
            hudTravelKind, hudTravelName = '', ''
            hudActivity = ''
            destinationText:SetText('')
        end
        hudPhase = message
        statusFrame:Show()
    end
end

SLASH_WOTLKBUDDYSTATUS1 = '/wbtstatus'
SlashCmdList['WOTLKBUDDYSTATUS'] = function(message)
    local phase,id=string.match(message or '', '^(%a+) (%d+)$')
    id=tonumber(id)
    if not phaseLabels[phase or ''] or not id or id>999999 then return end
    SlashCmdList['WOTLKBUDDYGOAL'](tostring(id))
    SlashCmdList['WOTLKBUDDYPHASE'](phase)
end

-- BEGIN HUD NAVIGATION CONTEXT
-- These are presentation-only strings. They never influence targeting,
-- movement, quest telemetry, combat, or spell casts.
local function travelActionLabel(kind, target, questName)
    if kind == 'enemies' then
        return 'Navigating to ' ..
            ((questName and questName ~= '' and questName) or 'quest') .. ' enemies'
    elseif kind == 'npc' and target and target ~= '' then
        return 'Navigating to ' .. target
    elseif kind == 'deathrun' then
        return 'Navigating to own corpse'
    elseif kind == 'corpse' then
        return 'Navigating to quest corpse'
    elseif kind == 'firing' then
        return 'Navigating to firing position'
    elseif kind == 'planning' then
        return 'Planning a route around nearby enemies'
    elseif kind == 'retreat' then
        return 'Retreating to change approach'
    elseif kind == 'detour' then
        return 'Moving around enemy group'
    end
    return nil
end

SLASH_WOTLKBUDDYTRAVEL1 = '/wbttravel'
SlashCmdList['WOTLKBUDDYTRAVEL'] = function(message)
    if message == 'activityclear' then
        hudActivity = ''
    elseif message == 'assess' or message == 'range' then
        hudActivity = message
    elseif message == 'clear' then
        hudTravelKind, hudTravelName = '', ''
        hudActivity = ''
        destinationText:SetText('')
    elseif message == 'enemies' or message == 'corpse' or
            message == 'firing' or message == 'deathrun' or
            message == 'planning' or message == 'retreat' or message == 'detour' then
        hudTravelKind, hudTravelName = message, ''
    else
        -- Accept only a bounded NPC name, not an arbitrary Lua expression
        -- or command string. Names originate in validated quest profiles.
        local npc = string.match(message or '', "^npc ([A-Za-z][A-Za-z '%-]*)$")
        if not npc or string.len(npc) > 64 then return end
        hudTravelKind, hudTravelName = 'npc', npc
    end
    statusFrame:Show()
end
local tacticalLabels = {
    assess='Assessing nearby enemies and linked pull',
    range='Target out of range; adjusting approach'
}
SLASH_WOTLKBUDDYACTIVITY1 = '/wbtaction'
SlashCmdList['WOTLKBUDDYACTIVITY'] = function(message)
    if message == 'clear' then
        hudActivity = ''
    elseif tacticalLabels[message] then
        hudActivity = message
    else
        return
    end
    statusFrame:Show()
end
-- END HUD NAVIGATION CONTEXT

local statusElapsed = 0
statusFrame:SetScript('OnUpdate', function(_, elapsed)
    statusElapsed = statusElapsed + elapsed
    if statusElapsed < 0.20 then return end
    statusElapsed = 0
    if hudQuestId > 0 and hudQuestName == ('Quest '..hudQuestId) then
        setQuestGoal(hudQuestId)
    end
    local goal = phaseLabels[hudPhase] or phaseLabels.idle
    if hudQuestId > 0 then
        goal = goal .. ': ' .. hudQuestName
    end
    goalText:SetText('Goal: ' .. string.sub(goal, 1, 65))
    local action = phaseLabels[hudPhase] or 'Standing by'
    if UnitIsDeadOrGhost('player') then
        action = (UnitIsGhost('player') and (workLabels[hudWorkKind] or travelActionLabel(hudTravelKind, hudTravelName, hudQuestName) or 'Ghost: recovering corpse')) or 'Dead: awaiting spirit release'
    elseif LootFrame and LootFrame:IsShown() then
        action = 'Looting corpse'
    elseif ClassTrainerFrame and ClassTrainerFrame:IsShown() then
        action = 'Training Mage spells'
    elseif UnitCastingInfo and UnitCastingInfo('player') then
        local spell = UnitCastingInfo('player')
        action = 'Casting ' .. tostring(spell)
    elseif UnitChannelInfo and UnitChannelInfo('player') then
        local spell = UnitChannelInfo('player')
        action = 'Channeling ' .. tostring(spell)
    elseif UnitAffectingCombat('player') then
        action = 'Combat'
    elseif hudWorkKind~='' then
        action=workLabels[hudWorkKind]
    elseif tacticalLabels[hudActivity] then
        action = tacticalLabels[hudActivity]
    elseif travelActionLabel(hudTravelKind, hudTravelName, hudQuestName) then
        -- Keep the actual destination visible during paused Detour movement,
        -- steering corrections, and proactive hostile scans. GetUnitSpeed
        -- drops to zero during those pauses and must not hide the goal.
        action = travelActionLabel(hudTravelKind, hudTravelName, hudQuestName)
    elseif GetUnitSpeed and (GetUnitSpeed('player') or 0) > 0.2 then
        action = travelActionLabel(
            hudPhase == 'hunt' and 'enemies' or '', '', hudQuestName
        ) or 'Navigating'
    elseif hudPhase == 'hunt' then
        action = 'Searching for quest enemies'
    elseif hudPhase == 'turnin' then
        action = 'Interacting with quest giver'
    end
    updateWorkText()
    if action ~= hudLastAction then
        hudLastAction = action
        hudLastActive = GetTime()
        actionText:SetText('Action: ' .. string.sub(action, 1, 67))
    end
end)
statusFrame:Hide()
SLASH_WOTLKBUDDYHUD1 = '/wbthud'
SlashCmdList['WOTLKBUDDYHUD'] = function(message)
    if message == 'show' then statusFrame:Show()
    elseif message == 'hide' then statusFrame:Hide() end
end

queryCompletions()
publish()
