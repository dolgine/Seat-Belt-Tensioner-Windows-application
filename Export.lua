package.path = package.path .. ";.\\LuaSocket\\?.lua"
package.cpath = package.cpath .. ";.\\LuaSocket\\?.dll"

local socket = require("socket")
local udp = socket.udp()
udp:settimeout(0)
udp:setpeername("127.0.0.1", 6000)

local lastVel = {x = 0, y = 0, z = 0}
local lastTime = 0

local function sendTelemetry(t)
    if LoIsObjectExportAllowed() then
        local ok, vel = pcall(LoGetVectorVelocity)
        if ok and vel then
            local dt = t - lastTime
            if dt > 0 then
                local ax = (vel.x - lastVel.x) / dt
                local ay = (vel.y - lastVel.y) / dt
                local az = (vel.z - lastVel.z) / dt

                local gx = ax / 9.81
                local gy = ay / 9.81
                local gz = az / 9.81

                local msg = string.format("ACC:%.2f,%.2f,%.2f|GF:%.2f,%.2f,%.2f",
                    ax, ay, az,
                    gx, gy, gz)

                udp:send(msg)
            end
            lastVel = vel
            lastTime = t
        else
            udp:send("GF:0.00,0.00,0.00")
        end
    else
        udp:send("GF:0.00,0.00,0.00")
    end
end

function LuaExportActivityNextEvent(t)
    sendTelemetry(t)
    return t + 0.1
end
