"""Only on the test branch of a fork: writes imgui's input state to a file whenever it changes."""

from __future__ import annotations

import os
import time
from typing import Any

from imgui_bundle import hello_imgui, imgui

from editor_gui import window_title


def trace(runner_params: hello_imgui.RunnerParams) -> None:
  path = os.environ.get("XKNX_STATE_TRACE")
  if not path:
    return
  out = open(f"{path}.{os.getpid()}", "w", encoding="utf-8", buffering=1)  # noqa: SIM115
  callbacks = runner_params.callbacks
  after = callbacks.post_new_frame
  last: list[Any] = [None, time.time()]

  def name(window: Any) -> str:
    return window.name.split("##")[0][:24] if window is not None else "-"

  def look() -> dict[str, Any]:
    io, g = imgui.get_io(), imgui.get_current_context()
    view = imgui.get_main_viewport()
    library = window_title._library()
    handle = window_title.ctypes.c_void_p(window_title._window())
    attribute = lambda n: library.glfwGetWindowAttrib(handle, n) if library else -1  # noqa: E731
    return {
      "display": (io.display_size.x, io.display_size.y),
      "view": (view.size.x, view.size.y),
      "mouse": (round(io.mouse_pos.x), round(io.mouse_pos.y)),
      "down": [bool(imgui.is_mouse_down(b)) for b in range(3)],
      "active": g.active_id,
      "active window": name(g.active_id_window),
      "hovered": name(g.hovered_window),
      "nav": name(g.nav_window),
      "moving": name(g.moving_window),
      "queue": len(g.input_events_queue),
      "popups": len(g.open_popup_stack),
      "focus lost": io.app_focus_lost,
      "accepting": io.app_accepting_events,
      "focused": attribute(0x00020001),
      "iconified": attribute(0x00020002),
      "glfw hovered": attribute(0x0002000B),
      "want": (io.want_capture_mouse, io.want_text_input),
      "text": g.input_text_state.get_text()[-12:] if g.active_id and g.active_id == g.input_text_state.id_ else None,
      "tab": bool(imgui.is_key_down(imgui.Key.tab)),
      "ctrl": io.key_ctrl,
      "s": bool(imgui.is_key_down(imgui.Key.s)),
    }

  def post_new_frame() -> None:
    try:
      before = look()
    except Exception as e:
      before = {"error": repr(e)}
    if after is not None:
      after()
    now, gap = time.time(), time.time() - last[1]
    last[1] = now
    if gap > 0.15:
      before["frame after"] = round(gap, 2)
    if before != last[0]:
      out.write(f"{time.time():.3f} {imgui.get_frame_count()} {before}\n")
      last[0] = before

  callbacks.post_new_frame = post_new_frame
