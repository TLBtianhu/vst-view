-- Temporary, read-only action. Defer a no-op so REAPER creates no undo point.
local r = reaper
r.defer(function() end)
local dir = select(2, r.get_action_context()):match('^(.*/)')
local request = io.open(dir .. "request", "rb")
if not request then return end
local slot = tonumber(request:read("*l")) -- 0 for inventory only
local at = tonumber(request:read("*l"))
local target = request:read("*a")
request:close()
local out = io.open(dir .. "partial", "wb")
if not out then return end

local function automation(track, fx)
  local values = {}
  for i = 0, r.TrackFX_GetNumParams(track, fx) - 1 do
    local env = r.GetFXEnvelope(track, fx, i, false)
    if env then
      local ok, chunk = r.GetEnvelopeStateChunk(env, "", false)
      local _, ident = r.TrackFX_GetParamIdent(track, fx, i)
      -- Only the numeric suffix of index:ParamID is a VST3 parameter ID.
      local id = ident:match("^%d+:(%d+)$")
      if id and ok and chunk:match("\nACT 1%s") then
        local v
        if at then
          -- VST3 parameter envelopes contain normalized values. Request one
          -- sample at project time directly, including automation items.
          local _, value = r.Envelope_Evaluate(env, at, 0, 1)
          v = r.ScaleFromEnvelopeMode(r.GetEnvelopeScalingMode(env), value)
        else
          v = r.TrackFX_GetParamNormalized(track, fx, i)
        end
        if v >= 0 and v <= 1 then
          table.insert(values, id .. "=" .. tostring(v))
        end
      end
    end
  end
  return table.concat(values, ",")
end

local function scan()
  local project = r.EnumProjects(-1, "")
  for i = 0, r.CountTracks(project) do
    local track = i == 0 and r.GetMasterTrack(project) or r.GetTrack(project, i-1)
    local key = i == 0 and "master" or tostring(i)
    local _, name = r.GetTrackName(track)
    out:write("T\0", key, "\0", name, "\0")
    if slot == 0 or key == target or name:lower() == target:lower() then
      for j = 0, r.TrackFX_GetCount(track)-1 do
        local function get(k)
          local ok, v = r.TrackFX_GetNamedConfigParm(track, j, k)
          return ok and v or ""
        end
        if (slot == 0 or slot == j+1) and get("fx_type"):match("^VST3") then
          local state, params = "", ""
          if slot > 0 then
            state = get("vst_chunk")
            params = automation(track, j)
          end
          out:write("F\0", j+1, "\0", get("fx_name"), "\0", get("fx_ident"),
                    "\0", state, "\0", params, "\0")
        end
      end
    end
  end
  if r.EnumProjects(-1, "") ~= project then error("Active project changed during read") end
end
local ok, err = pcall(scan)
if not ok then out:write("E\0", tostring(err), "\0") end
out:close()
os.rename(dir .. "partial", dir .. "result")
