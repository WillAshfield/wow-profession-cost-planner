-- Model only the UI calls used by the addon, without performing any game operations.
print = function() end
local Object = {}
Object.__index = Object
objects, SlashCmdList, UISpecialFrames = {}, {}, {}
local function noop() end
for _, method in ipairs({
    "SetSize", "SetPoint", "SetFrameStrata", "SetClampedToScreen", "SetMovable",
    "EnableMouse", "RegisterForDrag", "StartMoving", "StopMovingOrSizing", "SetAllPoints",
    "SetColorTexture", "SetWidth", "SetJustifyH", "SetWordWrap", "SetFrameLevel",
    "SetAutoFocus", "SetMaxLetters", "SetFocus", "ClearFocus", "HighlightText",
    "SetOwner", "RegisterEvent", "UnregisterEvent",
}) do Object[method] = noop end

function CreateFrame(kind, name, parent, template)
    local obj = setmetatable({kind = kind, parent = parent, template = template,
        shown = true, enabled = true, scripts = {}}, Object)
    table.insert(objects, obj)
    if name then _G[name] = obj end
    return obj
end
function Object:CreateFontString() return CreateFrame("Label", nil, self) end
function Object:CreateTexture() return CreateFrame("Texture", nil, self) end
function Object:GetFrameLevel() return 1 end
function Object:SetText(text) self.text = text end
function Object:GetText() return self.text end
function Object:SetEnabled(value) self.enabled = value end
function Object:SetScript(key, fn) self.scripts[key] = fn end
function Object:IsShown() return self.shown end
function Object:SetShown(value)
    if self.shown ~= value then
        self.shown = value
        local fn = self.scripts[value and "OnShow" or "OnHide"]
        if fn then fn(self) end
    end
end
function Object:Hide() self:SetShown(false) end
function Object:Show() self:SetShown(true) end
function Object:visible() return self.shown and (not self.parent or self.parent:visible()) end

UIParent = CreateFrame("Root")
GameTooltip = CreateFrame("Tooltip")
C_Item = {GetItemCount = function() return count or 0 end}
function event(key, arg) CraftLedgerWindow.scripts.OnEvent(CraftLedgerWindow, key, arg) end
function find(key)
    for _, obj in ipairs(objects) do
        if obj:visible() and (obj.text == key or obj.kind == key or obj.index == key) then return obj end
    end
end
function click(key)
    local obj = assert(find(key), "Missing control " .. key)
    assert(obj.enabled)
    obj.scripts.OnClick(obj)
end
