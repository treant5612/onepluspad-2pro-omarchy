-- SPDX-License-Identifier: MIT
-- Omarchy loads every file in this directory. This one loads
-- ~/.config/hypr/opd2413.lua, so hyprland.lua needs no edit. Delete either
-- file to go back to Omarchy's defaults.
if package.searchpath("hypr.opd2413", package.path) then
  require("hypr.opd2413")
end
