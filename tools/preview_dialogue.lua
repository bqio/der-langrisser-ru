-- Mesen 2. Only the running debug copy is patched.
local file = assert(io.open(dir .. "dialogue.state", "rb"))
local scene = file:read("*a")
file:close()
local mode, bank, row = "game", 1, 1
for i,b in ipairs(banks) do if b.id == 9 then bank = i end end
local old, resume, request = {}, nil, nil
local ptr = 0x120000 + 8*3
local mem = emu.memType.snesPrgRom
local original = banks[1].entries[1][2]
local page, elapsed, advance = 1, 0, false
local variant = 1
local function point(address)
    for i=0,2 do
        emu.write(ptr+i, (address >> (8*i)) & 255, mem)
    end
end
local function execute()
    if not request then return end
    local action = request
    request = nil
    if action == "exit" then
        point(original)
        mode = "game"
        emu.loadSavestate(resume)
        resume = nil
    else
        if not resume then resume = emu.createSavestate() end
        mode = action
        page, elapsed = 1, 0
        local entry = banks[bank].entries[row]
        point(entry[2])
        emu.loadSavestate(scene)
        -- ev08 at WRAM $7FC000. Anchor visible units at the villager's row
        -- so the dialogue window doesn't follow them off the screen.
        local unit = entry[2+variant*2]
        local ram = emu.memType.snesWorkRam
        for slot=0xb000,0xb4e0,0x60 do
            if emu.read(slot+1,ram)==unit and emu.read(slot+7,ram)~=255 then
                emu.write(slot+7,0x17,ram)
            end
        end
        emu.write(0x1c1bd, unit, ram)
        emu.write(0x1c1bf, entry[3+variant*2], ram)
        -- The checkpoint predates the Cyrillic default name.
        for i=0,5 do
            emu.write(0x1ccb+i, emu.read(0x45e7+i,mem),emu.memType.snesWorkRam)
        end
    end
end
for _,pc in ipairs({0x008190,0x808190}) do
    emu.addMemoryCallback(execute, emu.callbackType.exec, pc, pc)
end
local function control(k)
    advance = false
    local function hit(button) return k[button] and not old[button] end
    if mode == "game" then
        if k.l and k.r and k.select and not (old.l and old.r and old.select) then
            request = "menu"
        end
    elseif hit("start") or (mode == "menu" and hit("b")) then
        request = "exit"
    elseif hit("b") then
        request = "menu"
    elseif hit("select") then
        local count = (#banks[bank].entries[row]-3)//2
        if count > 1 then
            variant = variant % count + 1
            request = mode
        end
    elseif hit("y") then
        local id = banks[bank].id
        local target = id < 8 and 8 or id < 83 and 83 or id < 94 and 94 or 0
        for i,b in ipairs(banks) do if b.id == target then bank = i end end
        row, variant, request = 1, 1, "menu"
    elseif hit("l") or hit("r") then
        bank = (bank-1 + (hit("r") and 1 or -1)) % #banks + 1
        row, variant = 1, 1
        request = "menu"
    elseif hit("left") or hit("right") or hit("up") or hit("down") then
        local delta = hit("left") and -1 or hit("right") and 1 or hit("up") and -10 or 10
        row = (row-1+delta) % #banks[bank].entries + 1
        variant = 1
        request = mode
    elseif hit("x") or (mode == "menu" and hit("a")) then
        request = "view"
    elseif hit("a") and page < banks[bank].entries[row][3]
           and elapsed >= (page == 1 and 240 or 150) then
        advance = true
        page, elapsed = page+1, 0
    end
    old = k
end
emu.addEventCallback(function()
    local k = emu.getInput(0)
    control(k)
    if mode ~= "game" or request then
        local keys = {}
        for key in pairs(k) do keys[key] = false end
        keys.a = advance
        emu.setInput(keys, 0)
    end
end, emu.eventType.inputPolled)
emu.addEventCallback(function()
    if mode == "game" then return end
    elapsed = elapsed+1
    local b = banks[bank]
    local name = b.id == 94 and "text8ce" or b.id == 95 and "text8ne" or string.format("sc%02d",b.id)
    local label = string.format("%s  #%03d  (%d/%d)", name,b.entries[row][1],row,#b.entries)
    local count = (#b.entries[row]-3)//2
    if count > 1 then label = label .. string.format(" S%d/%d",variant,count) end
    local function line(y,s)
        emu.drawString(24,y,s,0xffffff,0x00132336)
    end
    if mode == "menu" then
        emu.drawRectangle(12,32,232,156,0x00132336,true)
        line(44,"DER LANGRISSER   /   DIALOGUE")
        line(66,label)
        line(90,"L/R           Script bank")
        line(104,"Left/Right    Entry -/+1")
        line(118,"Up/Down       Entry -/+10")
        line(132,"A             Preview")
        line(146,"B / Start     Resume game")
        line(160,"Y             Next section")
    else
        local total = b.entries[row][3]
        emu.drawRectangle(12,191,232,31,0x00132336,true)
        local ready = elapsed >= (page == 1 and 240 or 150)
        line(194,label .. string.format("   %d/%d %s",page,total,ready and "" or "..."))
        line(207,"A Page   X Replay   B Menu   Start Exit")
    end
end, emu.eventType.endFrame)
