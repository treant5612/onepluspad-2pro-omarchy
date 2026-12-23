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

-- No lid binding: Omarchy already binds "switch:on:gpio-keys" and
-- "switch:off:gpio-keys", the name of this tablet's cover switch.
