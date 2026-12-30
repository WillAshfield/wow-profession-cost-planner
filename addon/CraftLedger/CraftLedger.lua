local addonName, addon = ...
local plan, page, tab = nil, 1, "items"
local rows, pageSize = {}, 7
local width, height = 624, 504
local window = CreateFrame("Frame", "CraftLedgerWindow", UIParent)
window:SetSize(width, height)
window:SetPoint("CENTER")
window:SetFrameStrata("DIALOG")
window:SetClampedToScreen(true)
window:SetMovable(true)
window:EnableMouse(true)
window:RegisterForDrag("LeftButton")
window:SetScript("OnDragStart", function(self) self:StartMoving() end)
window:SetScript("OnDragStop", function(self) self:StopMovingOrSizing() end)
window:Hide()
table.insert(UISpecialFrames, "CraftLedgerWindow")

local function background(parent, r, g, b)
    local texture = parent:CreateTexture(nil, "BACKGROUND")
    texture:SetAllPoints()
    texture:SetColorTexture(r, g, b, 0.98)
    return texture
end

local function label(parent, x, y, size, font, align)
    local text = parent:CreateFontString(nil, "OVERLAY", font or "GameFontHighlight")
    text:SetPoint("TOPLEFT", x, -y)
    text:SetWidth(size)
    text:SetJustifyH(align or "LEFT")
    text:SetWordWrap(false)
    return text
end

local function button(parent, text, x, y, size, action)
    local b = CreateFrame("Button", nil, parent, "UIPanelButtonTemplate")
    b:SetSize(size, 26)
    b:SetPoint("TOPLEFT", x, -y)
    b:SetText(text)
    b:SetScript("OnClick", action)
    return b
end

background(window, 0.065, 0.05, 0.11)
local header = window:CreateTexture(nil, "ARTWORK")
header:SetPoint("TOPLEFT")
header:SetSize(width, 3)
header:SetColorTexture(0.86, 0.66, 0.32, 1)
label(window, 22, 19, 360, "GameFontNormalLarge"):SetText("CraftLedger  /  Midnight Alchemy")
local close = CreateFrame("Button", nil, window, "UIPanelCloseButton")
close:SetPoint("TOPRIGHT", -4, -5)
close:SetScript("OnClick", function() window:Hide() end)

local meta = label(window, 22, 51, 580)
local note = label(window, 22, 73, 580, "GameFontNormal")
local body = CreateFrame("Frame", nil, window)
body:SetAllPoints()
local welcome = label(window, 28, 175, 568, "GameFontHighlightLarge", "CENTER")
welcome:SetWordWrap(true)
welcome:SetText("Open a recipe, shopping list or conditional route in the web planner.\n\n"
    .. "Choose Export to WoW, then click Import here and paste the code.")
local progress = label(body, 320, 114, 280, "GameFontNormal", "RIGHT")
local headings = label(body, 22, 146, 270, "GameFontNormalSmall")
local amountHeading = label(body, 296, 146, 133, "GameFontNormalSmall", "RIGHT")
local costHeading = label(body, 446, 146, 153, "GameFontNormalSmall", "RIGHT")
local summary = label(body, 22, 428, 580, "GameFontNormal")
local pageLabel = label(body, 444, 468, 100, nil, "CENTER")

local function bagCount(id)
    if not C_Item or not C_Item.GetItemCount then return "?" end
    local ok, n = pcall(C_Item.GetItemCount, id)
    if not ok or (issecretvalue and issecretvalue(n)) or type(n) ~= "number" then return "?" end
    return tostring(n)
end

local refresh
local function switch(key)
    tab, page = key, 1
    refresh()
end

local materials = button(body, "Materials", 20, 106, 125, function() switch("items") end)
local crafts = button(body, "Crafts", 151, 106, 125, function() switch("crafts") end)
local prev = button(body, "<", 397, 461, 46, function()
    page = page - 1
    refresh()
end)
local nextPage = button(body, ">", 550, 461, 46, function()
    page = page + 1
    refresh()
end)

for i = 1, pageSize do
    local row = CreateFrame("Button", nil, body)
    row:SetSize(width - 40, 34)
    row:SetPoint("TOPLEFT", 20, -163 - (i - 1) * 37)
    row.bg = background(row, 0.13, 0.11, 0.19)
    row.title = label(row, 8, 10, 272)
    row.amount = label(row, 280, 10, 129, nil, "RIGHT")
    row.price = label(row, 414, 10, 162, nil, "RIGHT")
    row:SetScript("OnEnter", function(self)
        GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
        GameTooltip:SetText(self.tip)
        GameTooltip:Show()
    end)
    row:SetScript("OnLeave", function() GameTooltip:Hide() end)
    row:SetScript("OnClick", function(self)
        addon.toggle(plan, CraftLedgerDB, tab, self.index)
        refresh()
    end)
    rows[i] = row
end

local function renderRow(row, item, index, done)
    row.index = index
    row:Show()
    row.title:SetText((done and "|cff71e3ad[x] |r" or "[ ] ") .. item.name)
    row.tip = item.name
    if done then row.bg:SetColorTexture(0.09, 0.22, 0.19, 1)
    else row.bg:SetColorTexture(0.13, 0.11, 0.19, 1) end
    if tab == "items" then
        row.amount:SetText(bagCount(item.id) .. " / " .. item.qty)
        local cost = addon.price(item.cost)
        if item.available < item.qty then
            cost = item.available == 0 and "Unavailable" or cost .. " *"
            row.tip = row.tip .. "\nAuction supply short by " .. (item.qty - item.available)
        end
        row.price:SetText(cost)
    elseif plan.route then
        row.amount:SetText(item.before .. " -> " .. item.after)
        row.price:SetText(addon.price(item.cost))
    else
        row.amount:SetText(tostring(item.qty))
        row.price:SetText(item.missing and "Unknown" or "Reported")
    end
end

refresh = function()
    welcome:SetShown(not plan)
    body:SetShown(plan ~= nil)
    if not plan then
        meta:SetText("No plan saved for this character")
        note:SetText("Type /craftledger to toggle this window.")
        return
    end
    local list = plan[tab]
    local totalPages = math.ceil(#list / pageSize)
    page = math.max(1, math.min(page, totalPages))
    local start = (page - 1) * pageSize
    local completed = 0
    for i = 1, #list do
        if CraftLedgerDB[tab][i] then completed = completed + 1 end
    end
    local isExample = CraftLedgerDB.code == addon.example
    meta:SetText((isExample and "Example  /  " or "") .. plan.region .. " snapshot  /  " .. plan.stamp)
    note:SetText(plan.route and "Conditional route. Skill gains are assumptions. Mark crafts in order."
        or "Click a row to track progress. Bag counts do not change the imported estimate.")
    materials:SetEnabled(tab ~= "items")
    crafts:SetEnabled(tab ~= "crafts")
    crafts:SetText(plan.route and "Route" or "Crafts")
    progress:SetText(completed .. " / " .. #list .. " complete")
    headings:SetText(tab == "items" and "MATERIAL" or "RECIPE")
    amountHeading:SetText(tab == "items" and "BAGS / REQUIRED" or plan.route and "SKILL" or "CRAFTS")
    costHeading:SetText((tab == "items" or plan.route) and "SNAPSHOT COST" or "REAGENTS")
    for i, row in ipairs(rows) do
        local item = list[start + i]
        if item then renderRow(row, item, start + i, CraftLedgerDB[tab][start + i])
        else row:Hide() end
    end
    if plan.status == "full" then
        summary:SetText("Estimated cost    " .. addon.price(plan.subtotal))
    elseif plan.status == "unavailable" then
        summary:SetText("Total unknown. No available supply.")
    else
        summary:SetText("Total unknown. Available subtotal    " .. addon.price(plan.subtotal)
            .. "    (* partial supply)")
    end
    pageLabel:SetText(page .. " / " .. totalPages)
    prev:SetEnabled(page > 1)
    nextPage:SetEnabled(page < totalPages)
end

local dialog = CreateFrame("Frame", nil, window)
dialog:SetAllPoints()
dialog:SetFrameLevel(window:GetFrameLevel() + 10)
dialog:EnableMouse(true)
background(dialog, 0.09, 0.07, 0.15)
dialog:Hide()
label(dialog, 30, 40, 560, "GameFontNormalLarge"):SetText("Import a CraftLedger plan")
label(dialog, 30, 97, 560):SetText("Paste the complete code from Export to WoW below.")
local box = CreateFrame("EditBox", nil, dialog, "InputBoxTemplate")
box:SetSize(550, 32)
box:SetPoint("TOPLEFT", 36, -134)
box:SetAutoFocus(false)
box:SetMaxLetters(addon.maxBytes + 1)
local message = label(dialog, 30, 203, 560, "GameFontNormal")
message:SetWordWrap(true)

local function dismiss()
    box:ClearFocus()
    box:SetText("")
    dialog:Hide()
end
local function showImport(code)
    dialog:Show()
    box:SetText(code or "")
    box:SetFocus()
    box:HighlightText()
    message:SetText((code and "Example prices are a past snapshot. Skill gains are hypothetical.\n" or "")
        .. "Import replaces the saved plan and progress on this character.")
end

button(dialog, "Import plan", 28, 290, 150, function()
    local code = box:GetText()
    local candidate, err = addon.parse(code)
    if not candidate then
        message:SetText(err .. " Your saved plan is unchanged.")
        return
    end
    CraftLedgerDB = { code = code, items = {}, crafts = {} }
    plan = candidate
    dismiss()
    switch("items")
end)
button(dialog, "Cancel", 186, 290, 120, dismiss)
box:SetScript("OnEscapePressed", dismiss)
button(window, "Import", 20, 461, 110, function() showImport() end)
if addon.example then
    button(window, "Try example", 138, 461, 128, function() showImport(addon.example) end)
end

window:SetScript("OnHide", dismiss)
window:SetScript("OnShow", function() refresh() end)
window:RegisterEvent("ADDON_LOADED")
window:SetScript("OnEvent", function(self, event, name)
    if event == "ADDON_LOADED" and name == addonName then
        self:UnregisterEvent("ADDON_LOADED")
        plan = addon.restore(CraftLedgerDB)
        self:RegisterEvent("BAG_UPDATE_DELAYED")
        SLASH_CRAFTLEDGER1 = "/craftledger"
        SLASH_CRAFTLEDGER2 = "/clp"
        SlashCmdList.CRAFTLEDGER = function()
            if self:IsShown() then self:Hide() else self:Show() end
        end
        print("|cffffce80CraftLedger|r loaded. Type /craftledger to open.")
    elseif event == "BAG_UPDATE_DELAYED" and self:IsShown() and tab == "items" then
        refresh()
    end
end)
