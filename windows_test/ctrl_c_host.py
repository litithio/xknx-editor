"""Starts the app in a console of its own and sends it Ctrl+C when a line arrives on stdin."""

import ctypes
import subprocess
import sys
import threading


def main() -> int:
  app = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL)
  print(app.pid, flush=True)

  def stop() -> None:
    sys.stdin.readline()
    ctypes.windll.kernel32.SetConsoleCtrlHandler(None, True)
    ctypes.windll.kernel32.GenerateConsoleCtrlEvent(0, 0)

  threading.Thread(target=stop, daemon=True).start()
  return app.wait()


if __name__ == "__main__":
  sys.exit(main())
