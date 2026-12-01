local util = require("util")

local M = {}

function M.greet(name)
  return util.format(name)
end

local function helper()
  return M.greet("lua")
end

return M
