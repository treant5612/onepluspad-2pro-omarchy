-- SPDX-License-Identifier: MIT
-- OnePlus Pad 2 Pro settings for Omarchy's Lua configuration of Hyprland.
-- opd2413.conf holds the same settings in the classic format.

-- 3392x2400 at scale 2 is 1696x1200. The panel also has a 90 Hz mode:
-- change mode to "3392x2400@90". Omarchy's display panel overrides this.
hl.monitor({ output = "DSI-1", mode = "3392x2400@120", position = "0x0", scale = 2 })

hl.config({
  input = {
    -- Keep touch on the internal panel when another display is connected.
    touchdevice = { output = "DSI-1" },
    touchpad = {
      natural_scroll = true,
      tap_to_click = true,
      disable_while_typing = true,
    },
  },
  misc = {
    key_press_enables_dpms = true,
    mouse_move_enables_dpms = true,
  },
})

-- Omarchy binds this switch too: it locks on close and wakes the display on
-- open. It leaves the panel to the lock screen, which blanks it only after 5 s
-- without input, and on external power nothing suspends the tablet meanwhile.
-- Hyprland runs both bindings. No binding for "off": Omarchy checks that the
-- cover really is open before it lights the panel.
hl.bind("switch:on:gpio-keys", function()
  -- dpms applies to every display if the named one is missing or disabled.
  if hl.get_monitor("DSI-1") then
    hl.dispatch(hl.dsp.dpms({ action = "disable", monitor = "DSI-1" }))
  end
end, { locked = true })
