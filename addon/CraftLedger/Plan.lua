-- Pure Lua 5.1. CL1 is data only. Never execute strings from the edit box or saved variables.
local _, addon = ...
local MAX = 9007199254740991
addon.maxBytes = 30000

local function check(ok)
    if not ok then error("Invalid CraftLedger plan", 0) end
end

local function number(text, minimum)
    check(text and #text <= 16 and text:match("^%d+$"))
    local n = tonumber(text)
    check(n >= (minimum or 0) and n <= MAX)
    return n
end

local function name(text)
    check(#text <= 384 and not text:gsub("%%%x%x", ""):find("%%"))
    local decoded = text:gsub("%%(%x%x)", function(hex)
        return string.char(tonumber(hex, 16))
    end)
    -- Reject chat links, texture, colour and other WoW markup.
    check(decoded:find("%S") and not decoded:find("[|%c%z]"))
    return decoded
end

local function fields(record, count)
    local values = {}
    for field in (record .. ","):gmatch("([^,]*),") do
        check(#values < count and field ~= "")
        values[#values + 1] = field
    end
    check(#values == count)
    return values
end

local function decode(code)
    check(type(code) == "string" and #code <= addon.maxBytes)
    check(code:sub(1, 4) == "CL1," and code:sub(-4) == ";END" and not code:find(";;", 1, true))
    check(not code:find("[^%w%%.,;:!~_*'()%-]"))
    local records = code:gmatch("([^;]+);")
    local header = fields(records(), 6)
    local region, stamp, mode, status = header[2], header[3], header[4], header[5]
    check(header[1] == "CL1" and region:match("^%a%a$"))
    check(stamp:match("^%d%d%d%d%-%d%d%-%d%dT%d%d:%d%d:%d%d%.?%d*Z$") and #stamp <= 28)
    check(mode == "L" or mode == "R")
    check(status == "full" or status == "partial" or status == "unavailable")
    local plan = {
        region = region:upper(), stamp = stamp:sub(1, 16):gsub("T", " ") .. " UTC",
        route = mode == "R", status = status, subtotal = number(header[6]),
        items = {}, crafts = {},
    }
    local seen, subtotal, stepsCost = {}, 0, 0
    local complete, supplied = true, false
    for record in records do
        check(#plan.items + #plan.crafts < 600)
        if record:sub(1, 2) == "M," then
            check(#plan.crafts == 0)
            local f = fields(record, 6)
            local id, qty, have, cost = number(f[2], 1), number(f[3], 1), number(f[4]), number(f[5])
            check(not seen[id] and id <= 2147483647 and have <= qty and (have > 0 or cost == 0))
            seen[id] = true
            subtotal = subtotal + cost
            supplied = supplied or have > 0
            complete = complete and have == qty
            table.insert(plan.items, { id = id, qty = qty, available = have, cost = cost, name = name(f[6]) })
        elseif plan.route then
            local f = fields(record, 5)
            local before, after, cost = number(f[2]), number(f[3]), number(f[4])
            local previous = plan.crafts[#plan.crafts]
            check(f[1] == "S" and before < after and (not previous or previous.after == before))
            stepsCost = stepsCost + cost
            table.insert(plan.crafts, { before = before, after = after, cost = cost, name = name(f[5]) })
        else
            local f = fields(record, 4)
            check(f[1] == "C" and (f[3] == "0" or f[3] == "1"))
            complete = complete and f[3] == "1"
            table.insert(plan.crafts, { qty = number(f[2], 1), missing = f[3] == "0", name = name(f[4]) })
        end
    end
    check(#plan.items > 0 and #plan.crafts > 0 and subtotal == plan.subtotal)
    check(status == (complete and "full" or supplied and "partial" or "unavailable"))
    check(not plan.route or (complete and stepsCost == subtotal))
    return plan
end

function addon.parse(code)
    local ok, plan = pcall(decode, code)
    if ok then return plan end
    return nil, "Invalid or incomplete plan. Copy the entire code again."
end

function addon.price(copper)
    return string.format("%.0fg %02ds %02dc", math.floor(copper / 10000),
        math.floor(copper / 100) % 100, copper % 100)
end

function addon.restore(db)
    if type(db) ~= "table" then return end
    local plan = addon.parse(db.code)
    if not plan then return end
    for _, key in ipairs({"items", "crafts"}) do
        if type(db[key]) ~= "table" then db[key] = {} end
        for i = 1, #plan[key] do
            db[key][i] = db[key][i] == true
            if key == "crafts" and plan.route and i > 1 and not db[key][i - 1] then
                db[key][i] = false
            end
        end
    end
    return plan
end

function addon.toggle(plan, db, key, index)
    if not plan[key][index] then return end
    local done = db[key]
    if plan.route and key == "crafts" then
        if index > 1 and not done[index - 1] then return end
        if index < #plan.crafts and done[index + 1] then return end
    end
    done[index] = not done[index]
end
