# SPDX-License-Identifier: MIT
"""Runs opd2413.lua with a stand-in for Hyprland's Lua interface."""

import shutil
import subprocess
import unittest

import support

LUA = shutil.which("lua") or shutil.which("lua5.4")

STUB = """
local connected, binds = arg[2] == "connected", {}
hl = {
  monitor = function() end,
  config = function() end,
  bind = function(keys, action, options) binds[#binds + 1] = { keys, action, options } end,
  get_monitor = function(name) return connected and name == "DSI-1" and {} or nil end,
  dispatch = function(call) print(call) end,
  dsp = { dpms = function(t) return "dpms " .. t.action .. " " .. tostring(t.monitor) end },
}
dofile(arg[1])
for _, bind in ipairs(binds) do
  print(bind[1], bind[3].locked)
  bind[2]()
end
"""


class CoverSwitch(unittest.TestCase):
    def run_config(self, state):
        return subprocess.run([LUA, "-", str(support.OMARCHY / "opd2413.lua"), state], input=STUB,
                              capture_output=True, text=True, check=True).stdout.splitlines()

    @unittest.skipUnless(LUA, "lua is not installed")
    def test_closing_turns_off_the_internal_panel_only(self):
        self.assertEqual(self.run_config("connected"),
                         ["switch:on:gpio-keys\ttrue", "dpms disable DSI-1"])
        # Without the panel, dpms would turn off the external display instead.
        self.assertEqual(self.run_config("missing"), ["switch:on:gpio-keys\ttrue"])

    def test_opening_is_left_to_omarchy(self):
        self.assertNotIn("switch:off", (support.OMARCHY / "opd2413.lua").read_text())


if __name__ == "__main__":
    unittest.main()
