"""Starts the app in a console of its own and sends it Ctrl+C when a line arrives on stdin."""

import ctypes
import subprocess
import sys
import threading


def main() -> int:
  app = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL)
  print(app.pid, flush=True)

  def stop() -> None:
    if sys.stdin.readline().strip() == "close":
      kernel, user = ctypes.windll.kernel32, ctypes.windll.user32
      kernel.GetConsoleWindow.restype = ctypes.c_void_p
      user.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
      user.PostMessageW(kernel.GetConsoleWindow(), 0x10, 0, 0)
      return
    ctypes.windll.kernel32.SetConsoleCtrlHandler(None, True)
    ctypes.windll.kernel32.GenerateConsoleCtrlEvent(0, 0)

  threading.Thread(target=stop, daemon=True).start()
  return app.wait()


if __name__ == "__main__":
  sys.exit(main())
