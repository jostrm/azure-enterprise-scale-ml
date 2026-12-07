local cjson = require "cjson.safe"

local Handler = { PRIORITY = 5, VERSION = "1.0.0" }

local function uuid(value)
  if type(value) == "string" and #value == 36
     and value:match("^%x%x%x%x%x%x%x%x%-%x%x%x%x%-%x%x%x%x%-%x%x%x%x%-%x%x%x%x%x%x%x%x%x%x%x%x$") then
    return value:lower()
  end
end

local function project(value)
  if type(value) == "string" and #value <= 64
     and value:match("^[a-z0-9][a-z0-9._%-]*$") then
    return value
  end
end

function Handler:log()
  local metadata = {
    schema = "aifactory.ai-gateway.kong-edge/v1",
    edge_request_id = ngx.var.kong_request_id,
    response_code = kong.response.get_status(),
  }
  local duration = tonumber(ngx.var.request_time)
  if duration and duration >= 0 and duration < math.huge then
    metadata.duration_ms = duration * 1000
  end

  -- Read only upstream response metadata, never a caller's claimed identity.
  -- Tables (duplicate headers) are rejected rather than choosing an authority.
  local headers = kong.service.response.get_headers()
  if headers then
    metadata.gateway_correlation_id = uuid(headers["x-aifactory-request-id"])
    if metadata.gateway_correlation_id then
      metadata.project_id = project(headers["x-aifactory-project-id"])
    end
  end

  local line = cjson.encode({ finops = metadata })
  if line then
    -- One small unbuffered write; Nginx's error logger would append request data.
    local output = io.open("/dev/stdout", "a")
    if output then
      output:setvbuf("no")
      output:write(line .. "\n")
      output:close()
    end
  end
end

return Handler
