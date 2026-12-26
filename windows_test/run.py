"""Drives a packaged XKNX Editor on Windows through its MCP server and browser UI, without a bus.

  python windows_test/run.py <scenario> <XKNX-Editor.exe> <work folder>

Each scenario writes <work folder>/<scenario>.json and a summary; the exit code tells whether all
checks passed. Only the sample files of this repository are used."""

import asyncio
import contextlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).parent.parent
PRODUCT = ROOT / "packages/prod/tests/fixtures/gira_2gang_button_interface.knxprod"
PROJECT = ROOT / "packages/proj/tests/fixtures/xknx_test_project_no_password.knxproj"
WINDOWS = sys.platform == "win32"
TOKEN, PASSWORD = "windows-test-token", "only-a-test"
CHECKS: list[tuple[str, bool, str]] = []
NOTES: dict[str, object] = {}


def check(name: str, ok: bool, detail: object = "") -> bool:
  CHECKS.append((name, bool(ok), str(detail)[:1500]))
  print(("ok   " if ok else "FAIL ") + name + (f"  [{str(detail)[:600]}]" if detail != "" else ""), flush=True)
  return bool(ok)


class App:
  """One editor with a data folder of its own. ``web`` serves the browser UI, else a window opens."""

  count = 0
  all: list["App"] = []

  def __init__(self, exe: list[str], home: Path, *, web: bool = True) -> None:
    App.count += 1
    App.all.append(self)
    self.exe, self.home, self.web = exe, home, web
    self.port = 18800 + 100 * list(SCENARIOS).index(sys.argv[1]) + 10 * App.count
    self.process: subprocess.Popen | None = None
    self.pid = 0
    home.mkdir(parents=True, exist_ok=True)
    data = home / "xknx-editor/xknx-editor" if WINDOWS else home / "Library/Application Support/xknx-editor"
    self.data = data
    data.mkdir(parents=True, exist_ok=True)
    (data / "mcp.json").write_text(json.dumps({"host": "127.0.0.1", "port": str(self.port), "token": TOKEN, "running": True}))

  def start(self, *extra: str, wait: bool = True) -> float:
    began = time.time()
    env = {**os.environ, "XKNX_WEB_PASSWORD": PASSWORD}
    env.update({"WIN_PD_OVERRIDE_LOCAL_APPDATA": str(self.home)} if WINDOWS else {"HOME": str(self.home)})
    command = [*self.exe, "--no-connect", "--no-bus-writes", "--new-instance", *extra]
    if self.web:
      command += [f"--web=127.0.0.1:{self.port + 1}", "--web-no-browser", "--web-no-tray"]
    if WINDOWS and self.web:
      command = [sys.executable, str(Path(__file__).parent / "ctrl_c_host.py"), *command]
      self.process = subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, creationflags=subprocess.CREATE_NEW_CONSOLE)
      assert self.process.stdout
      self.pid = int(self.process.stdout.readline())
    else:
      self.process = subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
      self.pid = self.process.pid
    if wait:
      self.ready(began)
    return round(time.time() - began, 1)

  def ready(self, began: float, limit: float = 180) -> None:
    urls = [f"http://127.0.0.1:{self.port}/mcp"] + ([f"http://127.0.0.1:{self.port + 1}/"] if self.web else [])
    for url in urls:
      while True:
        try:
          urlopen(url, timeout=3)
          break
        except HTTPError:
          break
        except OSError:
          assert self.process
          if self.process.poll() is not None or time.time() - began > limit:
            raise RuntimeError(f"does not start, exit code {self.process.poll()}\n{self.log()[-3000:]}") from None
          time.sleep(0.2)

  def stop(self, ctrl_c: bool = False) -> tuple[object, float]:
    """End it as a user does: Ctrl+C in the terminal, or closing the window."""
    assert self.process
    if WINDOWS and self.web and not ctrl_c:
      began = time.time()
      self.kill()
      return 0 if self.process.poll() is not None else "could not be killed", round(time.time() - began, 1)
    began = time.time()
    if WINDOWS and self.web:
      assert self.process.stdin
      with contextlib.suppress(OSError):
        self.process.stdin.write("stop\n")
        self.process.stdin.flush()
    elif WINDOWS:
      r = subprocess.run(["taskkill", "/PID", str(self.pid)], capture_output=True, text=True, errors="replace")
      NOTES.setdefault("taskkill", []).append((r.stdout + r.stderr).strip())  # type: ignore[union-attr]
    else:
      self.process.terminate()
    try:
      code: object = self.process.wait(60)
    except subprocess.TimeoutExpired:
      code = "had to be killed"
      self.kill()
    return code, round(time.time() - began, 1)

  def kill(self) -> None:
    assert self.process
    if WINDOWS:
      r = subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.pid)], capture_output=True, text=True, errors="replace")
      NOTES.setdefault("killed", []).append((r.stdout + r.stderr).strip()[:300])  # type: ignore[union-attr]
    else:
      self.process.kill()
    with contextlib.suppress(subprocess.TimeoutExpired):
      self.process.wait(20)

  def log(self) -> str:
    folder = self.data / "Logs" if WINDOWS else self.home / "Library/Logs/xknx-editor"
    files = sorted(folder.glob("*.log"), key=lambda p: p.stat().st_mtime) if folder.exists() else []
    text = "\n".join(p.read_text("utf-8", "replace") for p in files)
    return re.sub(r"\x1b\[[0-9;]*m", "", text)

  def noise(self) -> list[str]:
    lines = [z[:300] for z in self.log().splitlines() if re.search(r"\[(warning|error|critical)|Traceback|Error:|Fatal|access violation", z)]
    return sorted({re.sub(r"^\S*\d\d:\d\d:\d\d\S*\s*", "", z) for z in lines})

  def client(self):  # noqa: ANN201
    from fastmcp import Client
    from fastmcp.client.transports import StreamableHttpTransport

    return Client(StreamableHttpTransport(f"http://127.0.0.1:{self.port}/mcp", headers={"Authorization": f"Bearer {TOKEN}"}))


async def call(client: object, tool: str, /, **arguments: object) -> object:
  try:
    r = await client.call_tool(tool, arguments)  # type: ignore[attr-defined]
    return r.structured_content if r.structured_content is not None else r.data
  except Exception as e:
    return f"ERROR {type(e).__name__} {e}"[:900]


def failed(result: object) -> bool:
  return isinstance(result, str) and result.startswith("ERROR ")


async def good(client: object, tool: str, /, **arguments: object) -> object:
  r = await call(client, tool, **arguments)
  if failed(r):
    check(tool, False, r)
  return r


async def addresses(client: object) -> list[str]:
  r = await good(client, "project_list_group_addresses")
  return [x["name"] for x in r["items"]] if isinstance(r, dict) else []  # type: ignore[index]


async def everything(client: object) -> dict:
  out: dict = {"addresses": sorted(await addresses(client))}
  devices = await good(client, "project_list_devices")
  for d in devices["items"] if isinstance(devices, dict) else []:  # type: ignore[index]
    n = d["node_id"]
    out[str(n)] = [await good(client, t, node_id=n) for t in ("project_list_parameters", "project_list_com_objects")]
  return out


async def browser(app: App) -> dict:
  import httpx
  import websockets

  at = f"127.0.0.1:{app.port + 1}"
  async with httpx.AsyncClient(base_url=f"http://{at}") as c:
    wrong = (await c.post("/login", data={"password": "wrong"}, headers={"Origin": f"http://{at}"})).status_code
    right = (await c.post("/login", data={"password": PASSWORD}, headers={"Origin": f"http://{at}"})).status_code
    cookie = "; ".join(f"{k}={v}" for k, v in c.cookies.items())
    page = await c.get("/")
    files = {p: (await c.get(p)).status_code for p in sorted(set(re.findall(r'(?:src|href)="(/?[^"#:]+)"', page.text)))}
  size = 0
  async with websockets.connect(f"ws://{at}/ws", additional_headers={"Cookie": cookie}, origin=f"http://{at}", max_size=None) as ws:
    await ws.send(json.dumps([{"t": "size", "w": 1600, "h": 1000, "r": 1, "z": 1}]))
    end = time.time() + 4
    while time.time() < end:
      try:
        size += len(await asyncio.wait_for(ws.recv(), end - time.time()))
      except TimeoutError:
        break
  return {"wrong": wrong, "right": right, "page": page.status_code, "files": files, "bytes": size}


async def flow(exe: list[str], work: Path) -> None:
  """A working day: import a product, plan, back up, export, import, restart. Folder with spaces and umlauts."""
  app = App(exe, work / "Benutzer Jörg Müßig")
  files = work / "Häuser & Söhne (Test) 100%"
  files.mkdir(parents=True)
  shutil.copy(PRODUCT, files / "Tür Öffner.knxprod")
  shutil.copy(PROJECT, files / "Prüf Projekt.knxproj")
  NOTES["start"] = [app.start()]
  before: dict = {}
  async with app.client() as c:
    for page in (await good(c, "settings_get", query="language"))["pages"]:  # type: ignore[index]
      for s in page["settings"]:
        if "language" in s["key"] and s.get("choices"):
          german = next(v["value"] for v in s["choices"] if str(v["value"]).startswith("de"))
          await good(c, "settings_set", key=s["key"], value=german)
    b = await browser(app)
    check("browser UI signs in, draws and serves its files", b["wrong"] != 200 and b["right"] < 400 and b["page"] == 200 and b["bytes"] > 10000 and set(b["files"].values()) == {200}, b)
    r = await good(c, "catalog_import_product", path=str(files / "Tür Öffner.knxprod"))
    products = await good(c, "catalog_list_products")
    check("product imported", bool(products["items"]), r)  # type: ignore[index]
    await good(c, "project_new", path=str(files / "Einfamilienhaus Größe Ä.xknx"))
    for p in products["items"][:2] * 2:  # type: ignore[index]
      await good(c, "project_add_device", product_ref_id=p["product_ref_id"], hardware2program_ref_id=p["hardware2program_ref_id"])
    for name, dpt in (("Licht Küche ÄÖÜß", "1.001"), ("Temperatur °C", "9.001"), ("Szene 日本", None)):
      await good(c, "project_create_group_address", name=name, dpt=dpt)
    changed = 0
    for d in (await good(c, "project_list_devices"))["items"]:  # type: ignore[index]
      n = d["node_id"]
      parameters = await good(c, "project_list_parameters", node_id=n)
      for p in [q for q in parameters["items"] if q.get("access") == "READ_WRITE" and q["widget"]["type"] == "enum"][:8]:  # type: ignore[index]
        changed += not failed(await call(c, "project_set_parameter", node_id=n, parameter_ref_id=p["ref_id"], value="0" if p["value"] == "1" else "1"))
      objects = await good(c, "project_list_com_objects", node_id=n)
      for o in objects["items"][:2]:  # type: ignore[index]
        await good(c, "project_link_com_object", node_id=n, com_object_ref_id=o.get("com_object_ref_id") or o.get("ref_id"), group_address="0/0/1")
    check("parameters changed", changed > 0, changed)
    before = await everything(c)
    await good(c, "backup_create", comment="Größe")
    listed = await good(c, "backup_list")
    check("backup listed", "Größe" in json.dumps(listed, ensure_ascii=False), str(listed)[:300])
    for tool, name in (("project_export_group_addresses", "Gruppen Ä.csv"), ("project_export_group_addresses", "Gruppen Ä.xml"), ("project_export_knxproj", "Ausgabe Ö.knxproj")):
      extra = {"file_format": "csv"} if name.endswith("csv") else {}
      r = await good(c, tool, dest=str(files / name), **extra)
      check(f"{tool} {name}", (files / name).exists() and (files / name).stat().st_size > 100, r)
      r = await call(c, tool, dest=str(files / name), **extra)
      check(f"{tool} {name} over the existing file", not failed(r), r)
    NOTES["csv start"] = (files / "Gruppen Ä.csv").read_bytes()[:200].hex() if (files / "Gruppen Ä.csv").exists() else ""
    await good(c, "catalog_export_knxprod", hardware2program_ref_id=products["items"][0]["hardware2program_ref_id"], dest=str(files / "Katalog Ü.knxprod"))  # type: ignore[index]
    await good(c, "project_import_knxproj", source=str(files / "Ausgabe Ö.knxproj"), dest=str(files / "Wieder.xknx"))
    check("own export read back", sorted(await addresses(c)) == before["addresses"])
    r = await good(c, "project_import_knxproj", source=str(files / "Prüf Projekt.knxproj"), dest=str(files / "Fremd.xknx"))
    check("sample project imported", len(await addresses(c)) > 3, r)
    await good(c, "project_open", path=str(files / "Einfamilienhaus Größe Ä.xknx"))
    b = await browser(app)
    check("browser UI draws a project", b["bytes"] > 10000, b["bytes"])
  code, seconds = app.stop()
  check("ends", code == 0 and seconds < 15, (code, seconds))
  NOTES["start"].append(app.start())  # type: ignore[attr-defined]
  async with app.client() as c:
    await good(c, "project_open", path=str(files / "Einfamilienhaus Größe Ä.xknx"))
    after = await everything(c)
    check("everything is there after the restart", after == before, "" if after == before else "differs")
    check("catalog is there after the restart", bool((await good(c, "catalog_list_products"))["items"]))  # type: ignore[index]
  code, seconds = app.stop()
  check("ends with a project open", code == 0 and seconds < 15, (code, seconds))
  NOTES["log"] = app.noise()


def windows_of(pid: int) -> list[str]:
  import ctypes
  from ctypes import wintypes

  found: list[str] = []
  user = ctypes.windll.user32

  @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
  def each(hwnd: int, _: int) -> bool:
    owner = wintypes.DWORD()
    user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
    if owner.value == pid and user.IsWindowVisible(hwnd):
      text = ctypes.create_unicode_buffer(4000)
      user.GetWindowTextW(hwnd, text, 4000)
      found.append(text.value)
      children: list[str] = []

      @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
      def child(h: int, _: int) -> bool:
        t = ctypes.create_unicode_buffer(4000)
        user.GetWindowTextW(h, t, 4000)
        if t.value:
          children.append(t.value)
        return True

      user.EnumChildWindows(hwnd, child, 0)
      found.extend("  " + t for t in children)
    return True

  user.EnumWindows(each, 0)
  return found


def screenshot(to: Path) -> None:
  if not WINDOWS:
    return
  script = (
    "Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
    "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen;"
    "$i=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
    "$g=[System.Drawing.Graphics]::FromImage($i);$g.CopyFromScreen($b.Left,$b.Top,0,0,$i.Size);"
    f"$i.Save('{to}')"
  )
  r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, errors="replace")
  if r.returncode or not to.exists():
    print("no screenshot:", r.stderr[-400:])


async def window(exe: list[str], work: Path) -> None:
  """The real window (software OpenGL): opens, works, closes with its close button, five times."""
  app = App(exe, work / "home", web=False)
  file = work / "Fenster Ä.xknx"
  for nr in range(5):
    # From the second start on as Explorer does it: the project as argument.
    seconds = app.start(*([str(file)] if nr else []))
    async with app.client() as c:
      if nr == 0:
        await good(c, "catalog_import_product", path=str(PRODUCT))
        await good(c, "project_import_knxproj", source=str(PROJECT), dest=str(file))
      status = await good(c, "project_status")
      for _ in range(40):
        if isinstance(status, dict) and status.get("open"):
          break
        await asyncio.sleep(0.5)
        status = await good(c, "project_status")
      check(f"window start {nr}: project open", isinstance(status, dict) and bool(status.get("open")), str(status)[:300])
      await good(c, "project_create_group_address", name=f"Start {nr}")
    await asyncio.sleep(4)
    check(f"window start {nr}: ready in {seconds} s, window shown", bool(windows_of(app.pid)) if WINDOWS else True, windows_of(app.pid) if WINDOWS else "")
    screenshot(work / f"window-{nr}.png")
    code, took = app.stop()
    check(f"window start {nr}: closes by its close button", code == 0 and took < 20, (code, took))
  app.start(str(file))
  async with app.client() as c:
    names: list[str] = []
    for _ in range(40):
      if (await good(c, "project_status")).get("open"):  # type: ignore[union-attr]
        names = await addresses(c)
        break
      await asyncio.sleep(0.5)
    check("window: all five changes kept", {f"Start {n}" for n in range(5)} <= set(names), names)
  app.stop()
  NOTES["log"] = app.noise()
  NOTES["graphics"] = [z[:300] for z in app.log().splitlines() if "opengl" in z.lower()][:3]


async def nogl(exe: list[str], work: Path) -> None:
  """The normal package on a PC without a usable OpenGL driver: must say so, not vanish."""
  app = App(exe, work / "home", web=False)
  app.start(wait=False)
  await asyncio.sleep(25)
  shown = windows_of(app.pid) if WINDOWS else []
  screenshot(work / "nogl.png")
  assert app.process
  NOTES["shown"], NOTES["exit"], NOTES["log"] = shown, app.process.poll(), app.noise()
  check("says why there is no window, or shows one", bool(shown), shown)
  app.kill()


async def crash(exe: list[str], work: Path) -> None:
  """The process is killed at random moments while changes, backups and exports run."""
  rng = random.Random(20261226)
  app = App(exe, work / "home")
  file = work / "Absturz.xknx"
  promised: list[str] = []
  for nr in range(20):
    app.start()
    async with app.client() as c:
      if nr == 0:
        await good(c, "project_import_knxproj", source=str(PROJECT), dest=str(file))
      else:
        r = await call(c, "project_open", path=str(file))
        if not check(f"round {nr}: opens after the kill", not failed(r), r if failed(r) else ""):
          break
        names = await addresses(c)
        missing = [n for n in promised if n not in names]
        check(f"round {nr}: every confirmed change is there", not missing, (len(missing), missing[:6]) if missing else "")
        r = await call(c, "backup_list")
        check(f"round {nr}: backups readable", not failed(r), r if failed(r) else "")
    delay = rng.uniform(0.2, 4)
    killer = threading.Timer(delay, app.kill)

    async def work_on(nr: int = nr) -> None:
      async with app.client() as c:
        for i in range(10000):
          name = f"R{nr} N{i}"
          r = await asyncio.wait_for(c.call_tool("project_create_group_address", {"name": name}), 20)
          if r.is_error:
            return
          promised.append(name)
          if i % 7 == 3:
            await asyncio.wait_for(c.call_tool("backup_create", {"comment": name}), 20)
          if i % 7 == 5:
            await asyncio.wait_for(c.call_tool("project_export_knxproj", {"dest": str(work / "Absturz.knxproj")}), 20)

    killer.start()
    with contextlib.suppress(BaseException):
      await work_on()
    killer.join()
  NOTES["confirmed changes"] = len(promised)
  NOTES["left behind"] = sorted(str(p.relative_to(work)) for p in work.rglob("*") if re.search(r"tmp|partial|journal|writeback", p.name))[:40]
  NOTES["log"] = app.noise()


def lock(path: Path, share: int) -> Callable[[], None]:
  """Hold ``path`` open as another Windows program does (share 0: nobody else, 1: others may read)."""
  import ctypes
  from ctypes import wintypes

  k = ctypes.WinDLL("kernel32", use_last_error=True)
  k.CreateFileW.restype = wintypes.HANDLE
  k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
  k.CloseHandle.argtypes = [wintypes.HANDLE]
  handle = k.CreateFileW(str(path), 0x80000000, share, None, 3, 0, None)
  if handle == ctypes.c_void_p(-1).value:
    raise ctypes.WinError(ctypes.get_last_error())
  return lambda: k.CloseHandle(handle)


async def locked(exe: list[str], work: Path) -> None:
  """Files that other programs hold open: Excel, a virus scanner, a sync client."""
  app = App(exe, work / "home")
  file = work / "Gesperrt.xknx"
  app.start()
  async with app.client() as c:
    await good(c, "project_import_knxproj", source=str(PROJECT), dest=str(file))
    for tool, name in (("project_export_group_addresses", "offen in Excel.csv"), ("project_export_knxproj", "offen.knxproj")):
      dest = work / name
      extra = {"file_format": "csv"} if name.endswith("csv") else {}
      await good(c, tool, dest=str(dest), **extra)
      old = dest.read_bytes()
      for share, who in ((1, "reader"), (0, "exclusive")):
        free = lock(dest, share)
        r = await call(c, tool, dest=str(dest), **extra)
        free()
        check(f"{tool} onto a file held open ({who}): says so", failed(r), r)
        check(f"{tool} onto a file held open ({who}): old file kept", dest.read_bytes() == old)
      r = await call(c, tool, dest=str(dest), **extra)
      check(f"{tool}: works once the file is free", not failed(r), r if failed(r) else "")
    # A scanner that opens the project for moments, all the time
    halt = threading.Event()
    held = [0]

    def scan(share: int) -> None:
      while not halt.is_set():
        for p in (file, Path(f"{file}-journal")):
          with contextlib.suppress(OSError):
            free = lock(p, share)
            held[0] += 1
            time.sleep(0.03)
            free()
        time.sleep(0.02)

    for share, who in ((7, "scanner, shares everything"), (3, "reader without delete sharing"), (1, "reader without write sharing"), (0, "exclusive for moments")):
      halt.clear()
      held[0] = 0
      thread = threading.Thread(target=scan, args=(share,), daemon=True)
      thread.start()
      told, problems = [], []
      for i in range(60):
        r = await call(c, "project_create_group_address", name=f"S{share} N{i}")
        (problems if failed(r) else told).append(f"S{share} N{i}" if not failed(r) else str(r))
      halt.set()
      thread.join()
      names = await addresses(c)
      check(f"changes while a {who} is at the project ({held[0]} times)", not problems, f"{len(problems)} of 60: {problems[:2]}" if problems else "")
      check(f"  no confirmed change lost ({who})", all(n in names for n in told))
      check(f"  nothing shown that was refused ({who})", sum(n.startswith(f"S{share} ") for n in names) == len(told))
      check(f"  one more change afterwards ({who})", not failed(await call(c, "project_create_group_address", name=f"S{share} danach")))
    # Opening a project another program holds
    await good(c, "project_close")
    for share in (1, 0):
      free = lock(file, share)
      r = await call(c, "project_open", path=str(file))
      free()
      NOTES[f"open while held, share {share}"] = str(r)[:500]
      await call(c, "project_close")
    r = await call(c, "project_open", path=str(file))
    check("opens once it is free", not failed(r), r if failed(r) else "")
    # Write-protected file
    await good(c, "project_close")
    subprocess.run(["attrib", "+R", str(file)], check=True)
    r = await call(c, "project_open", path=str(file))
    r2 = await call(c, "project_create_group_address", name="schreibgeschützt")
    NOTES["write-protected"] = [str(r)[:400], str(r2)[:400]]
    check("a change to a write-protected project is refused", failed(r) or failed(r2), r2)
    await call(c, "project_close")
    subprocess.run(["attrib", "-R", str(file)], check=True)
    # The whole folder disappears (USB stick pulled) is not possible while files are open on Windows
  # Settings held open while the editor writes them
  settings = [p for p in app.data.glob("*.json") if p.name != "mcp.json"]
  NOTES["settings files"] = [p.name for p in settings]
  async with app.client() as c:
    frees = [lock(p, 1) for p in settings]
    r = await call(c, "settings_set", key="language", value="de")
    for free in frees:
      free()
    r2 = await call(c, "settings_set", key="language", value="fr")
    NOTES["settings while held"] = [str(r)[:400], str(r2)[:400]]
    check("settings can be changed once the file is free", not failed(r2), r2 if failed(r2) else "")
  code, seconds = app.stop()
  check("ends", code == 0, (code, seconds))
  app.start()
  async with app.client() as c:
    r = await call(c, "settings_get", query="language")
    check("the last setting is kept", '"fr"' in json.dumps(r), str(r)[:300])
  app.stop()
  NOTES["log"] = app.noise()


async def paths(exe: list[str], work: Path) -> None:
  """Long paths, odd names, network drives, a second drive letter."""
  app = App(exe, work / "home")
  app.start()
  # Files at a path beyond 260 characters cannot be reached by the test itself without the prefix.
  long = lambda p: Path("\\\\?\\" + str(p)) if WINDOWS else p  # noqa: E731
  async with app.client() as c:
    await good(c, "project_import_knxproj", source=str(PROJECT), dest=str(work / "Quelle.xknx"))
    for length in (200, 230, 245, 252, 258, 262, 300):
      folder = work / "lang" / str(length)
      while len(str(folder)) < length - 60:
        folder = folder / "Ordner mit langem Namen"[: max(3, length - 50 - len(str(folder)))]
      long(folder).mkdir(parents=True, exist_ok=True)
      name = "P" + "x" * (length - len(str(folder)) - 7) + ".xknx"
      file = folder / name
      r = await call(c, "project_import_knxproj", source=str(PROJECT), dest=str(file))
      steps = {"import": r}
      if not failed(r):
        steps["change"] = await call(c, "project_create_group_address", name="lang")
        steps["backup"] = await call(c, "backup_create", comment="lang")
        steps["knxproj"] = await call(c, "project_export_knxproj", dest=str(file.with_suffix(".knxproj")))
        steps["csv"] = await call(c, "project_export_group_addresses", file_format="csv", dest=str(file.with_suffix(".csv")))
        await call(c, "project_close")
        steps["open"] = await call(c, "project_open", path=str(file))
        steps["kept"] = "ok" if "lang" in await addresses(c) else "ERROR change missing"
      bad = {k: str(v)[:250] for k, v in steps.items() if failed(v)}
      NOTES[f"path of {len(str(file))} characters"] = bad or "all works"
    for name in ("Haus. .xknx", "CON.xknx", "Haus%20Nord.xknx", "Haus #1 [neu] {alt}; Ä’s.xknx", "ÄÖÜ 日本語 😀.xknx", "a:b.xknx", 'x"y.xknx'):
      r = await call(c, "project_new", path=str(work / name))
      r2 = r if failed(r) else await call(c, "project_create_group_address", name="x")
      real = [p.name for p in work.iterdir()]
      NOTES[f"name {name}"] = [str(r)[:250], "file there" if name in real else "NO FILE OF THIS NAME", str(r2)[:120] if failed(r2) else "change ok"]
    if WINDOWS:
      drive = str(work)[0]
      share = f"\\\\localhost\\{drive}$" + str(work)[2:]
      used = subprocess.run(["net", "use", "Q:", f"\\\\localhost\\{drive}$"], capture_output=True, text=True, errors="replace")
      NOTES["net use"] = (used.stdout + used.stderr).strip()
      subprocess.run(["subst", "R:", str(work)], check=False)
      for where, base in (("network path", Path(share)), ("network drive", Path("Q:" + str(work)[2:])), ("subst drive", Path("R:\\"))):
        file = base / f"{where}.xknx"
        r = await call(c, "project_import_knxproj", source=str(PROJECT), dest=str(file))
        r1 = await call(c, "project_create_group_address", name="Netz")
        r2 = await call(c, "backup_create", comment="Netz")
        r3 = await call(c, "project_close")
        await asyncio.sleep(1)
        r4 = await call(c, "project_open", path=str(file))
        names = await addresses(c)
        bad = [str(x)[:300] for x in (r, r1, r2, r3, r4) if failed(x)]
        check(f"project on a {where}", not bad and "Netz" in names and (work / file.name).exists(), bad)
        await call(c, "project_close")
      # The network goes away while a project is open
      await good(c, "project_open", path=str(Path("Q:" + str(work)[2:]) / "network drive.xknx"))
      subprocess.run(["net", "use", "Q:", "/delete", "/y"], capture_output=True)
      r = await call(c, "project_create_group_address", name="ohne Netz")
      r2 = await call(c, "project_close")
      NOTES["network drive gone"] = [str(r)[:300], str(r2)[:400]]
      subprocess.run(["net", "use", "Q:", f"\\\\localhost\\{drive}$"], capture_output=True)
      r = await call(c, "project_open", path=str(Path("Q:" + str(work)[2:]) / "network drive.xknx"))
      check("change made without the network is there again", not failed(r) and "ohne Netz" in await addresses(c), str(r)[:300])
  code, seconds = app.stop()
  check("ends", code == 0, (code, seconds))
  NOTES["log"] = app.noise()


async def two(exe: list[str], work: Path) -> None:
  """Two editors of one user (one data folder), and the same project in both."""
  first = App(exe, work / "home")
  second = App(exe, work / "home")
  file = work / "Zwei.xknx"
  (first.data / "mcp.json").write_text(json.dumps({"host": "127.0.0.1", "port": str(first.port), "token": TOKEN, "running": True}))
  first.start()
  async with first.client() as a:
    await good(a, "project_import_knxproj", source=str(PROJECT), dest=str(file))
    (second.data / "mcp.json").write_text(json.dumps({"host": "127.0.0.1", "port": str(second.port), "token": TOKEN, "running": True}))
    second.start()
    async with second.client() as b:
      r = await call(b, "project_open", path=str(file))
      NOTES["second editor opens the same project"] = str(r)[:600]
      told: list[str] = []
      if not failed(r):

        async def many(c: object, who: str) -> None:
          for i in range(40):
            if not failed(await call(c, "project_create_group_address", name=f"{who}{i}")):
              told.append(f"{who}{i}")

        await asyncio.gather(many(a, "A"), many(b, "B"))
      # Both import the same product into the one catalog
      r1, r2 = await asyncio.gather(*(call(c, "catalog_import_product", path=str(PRODUCT)) for c in (a, b)))
      check("both import the same product at the same time", not failed(r1) and not failed(r2), [str(r1)[:300], str(r2)[:300]])
  check("the second ends", second.stop()[0] == 0)
  first.kill()
  (first.data / "mcp.json").write_text(json.dumps({"host": "127.0.0.1", "port": str(first.port), "token": TOKEN, "running": True}))
  first.start()
  async with first.client() as a:
    r = await call(a, "project_open", path=str(file))
    names = await addresses(a)
    check("project of both opens, every confirmed change is there", not failed(r) and all(n in names for n in told), [str(r)[:200], len(told), [n for n in told if n not in names][:5]])
  first.stop()
  NOTES["log"] = first.noise()


def install(setup: str, *arguments: str) -> tuple[int, float]:
  began = time.time()
  r = subprocess.run([setup, "/SUPPRESSMSGBOXES", "/NORESTART", *arguments], timeout=600)
  return r.returncode, round(time.time() - began, 1)


def editors() -> list[int]:
  import psutil

  return [p.pid for p in psutil.process_iter(["name"]) if p.info["name"] == "XKNX-Editor.exe"]


async def installer(exe: list[str], work: Path) -> None:
  """Update of the last release with the new installer, as the app does it itself, then uninstall.
  ``exe``: the old installer and the new one."""
  old, new = exe
  target = Path(os.environ["LOCALAPPDATA"]) / "Programs/XKNX Editor"
  tasks = "/TASKS=startmenuicon,desktopicon,fileassoc,fileassocknxproj,softwaregl"
  check("last release installs", install(old, "/VERYSILENT", "/CURRENTUSER", tasks)[0] == 0 and (target / "XKNX-Editor.exe").exists())
  program = [str(target / "XKNX-Editor.exe")]
  app = App(program, work / "home", web=False)
  file = work / "Mein Haus Ä.xknx"
  shutil.copy(PROJECT, work / "Vom Elektriker.knxproj")
  app.start()
  async with app.client() as c:
    await good(c, "catalog_import_product", path=str(PRODUCT))
    await good(c, "project_import_knxproj", source=str(PROJECT), dest=str(file))
    await good(c, "project_create_group_address", name="aus der alten Version")
    await good(c, "backup_create", comment="alt")
    before = await everything(c)
    NOTES["old version"] = str(await call(c, "project_status"))[:300]
  check("last release ends", app.stop()[0] == 0)
  # The update while the window is open with the project, with the arguments of self_update.py
  shown = App(program, work / "home", web=False)
  shown.port = app.port
  (shown.data / "mcp.json").write_text(json.dumps({"host": "127.0.0.1", "port": str(app.port), "token": TOKEN, "running": True}))
  shown.start(str(file))
  await asyncio.sleep(5)
  NOTES["update"] = install(new, "/SILENT", "/CLOSEAPPLICATIONS", "/CURRENTUSER", "/RELAUNCH=1", f"/OPEN={file}")
  check("update installs over the running editor", NOTES["update"][0] == 0, NOTES["update"])  # type: ignore[index]
  assert shown.process
  check("old editor was closed", shown.process.poll() is not None, shown.process.poll())
  await asyncio.sleep(1)
  # The installer starts it as the signed-in user, with the usual data folder instead of this test's.
  for _ in range(60):
    if any("Mein Haus" in t for p in editors() for t in windows_of(p)):
      break
    await asyncio.sleep(1)
  titles = [t for p in editors() for t in windows_of(p)]
  check("new version started by itself with the project", any("Mein Haus" in t for t in titles), titles)
  screenshot(work / "after-update.png")
  for pid in editors():
    subprocess.run(["taskkill", "/PID", str(pid)], capture_output=True)
  for _ in range(40):
    if not editors():
      break
    await asyncio.sleep(0.5)
  check("closes", not editors())
  # A double click in Explorer
  os.environ["WIN_PD_OVERRIDE_LOCAL_APPDATA"] = str(work / "home")
  for name in ("Mein Haus Ä.xknx", "Vom Elektriker.knxproj"):
    os.startfile(work / name)  # type: ignore[attr-defined]
    shown.process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(400)"])
    try:
      shown.ready(time.time(), 60)
      await asyncio.sleep(10)
      async with shown.client() as c:
        status = await call(c, "project_status")
      if name.endswith(".xknx"):
        check(f"double click on {name}", isinstance(status, dict) and bool(status.get("open")), str(status)[:300])
        async with shown.client() as c:
          after = await everything(c)
          differs = [k for k in before if after.get(k) != before[k]]
          NOTES["read differently by the new version"] = [json.dumps([before[k], after.get(k)], ensure_ascii=False)[:1500] for k in differs]
          check("addresses are the same after the update", after["addresses"] == before["addresses"] and "aus der alten Version" in after["addresses"], len(after["addresses"]))
          check("devices are the same after the update", after.keys() == before.keys())
          strip = lambda d: [[(i.get("ref_id"), i.get("value"), i.get("group_addresses")) for i in part["items"]] for part in d]  # noqa: E731
          check("parameters and links are the same after the update", all(strip(after[k]) == strip(before[k]) for k in before if k != "addresses"))
          check("catalog is there after the update", bool((await good(c, "catalog_list_products"))["items"]))  # type: ignore[index]
          check("backup is there after the update", '"alt"' in json.dumps(await good(c, "backup_list")))
          check("the project can be changed", not failed(await good(c, "project_create_group_address", name="aus der neuen Version")))
      else:
        NOTES["double click on .knxproj"] = str(status)[:300]
        check("double click on a .knxproj shows a window", any(windows_of(p) for p in editors()))
    except Exception as e:
      check(f"double click on {name}", False, e)
    screenshot(work / f"double-click{Path(name).suffix}.png")
    shown.process.kill()
    for pid in editors():
      subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    await asyncio.sleep(2)
  remover = next(target.glob("unins*.exe"))
  code = install(str(remover), "/VERYSILENT")
  await asyncio.sleep(5)
  left = [str(p.relative_to(target)) for p in target.rglob("*")][:20] if target.exists() else []
  check("uninstalls and leaves nothing behind", code[0] == 0 and not left, (code, left))
  check("projects are kept", file.exists())
  r = subprocess.run(["reg", "query", r"HKCU\Software\Classes\.xknx", "/ve"], capture_output=True, text=True, errors="replace")
  check("file association is removed", "XKNXEditor" not in r.stdout, r.stdout)
  NOTES["log"] = app.noise()


THEORY = """
import ctypes, signal, sys, time
out = open(sys.argv[1], "w", buffering=1)
mode = sys.argv[2]
hit = []
def handler(*_):
  hit.append(1)
  out.write("handler called\\n")
if mode == "before":
  signal.signal(signal.SIGINT, handler)
out.write(f"attached {ctypes.windll.kernel32.AttachConsole(-1)}\\n")
signal.signal(signal.SIGINT, handler)
if mode == "console-handler":
  kind = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
  @kind
  def routine(event):
    handler()
    return 1
  ctypes.windll.kernel32.SetConsoleCtrlHandler(routine, True)
out.write("ready\\n")
end = time.time() + 12
while time.time() < end and not hit:
  time.sleep(0.05)
out.write(f"ends, hit {bool(hit)}\\n")
"""


async def ctrlc(exe: list[str], work: Path) -> None:
  """Ctrl+C in the terminal that --web was started from, and Stop in the menu of the tray icon."""
  import ctypes

  import psutil

  script = work / "theory.py"
  script.write_text(THEORY)
  windowless = str(Path(sys._base_executable).with_name("pythonw.exe"))  # type: ignore[attr-defined]
  for mode in ("after", "before", "console-handler"):
    out = work / f"theory-{mode}.txt"
    host = subprocess.Popen([sys.executable, str(Path(__file__).parent / "ctrl_c_host.py"), windowless, str(script), str(out), mode], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, creationflags=subprocess.CREATE_NEW_CONSOLE)
    await asyncio.sleep(4)
    assert host.stdin
    host.stdin.write("stop\n")
    host.stdin.flush()
    code: object
    try:
      code = host.wait(20)
    except subprocess.TimeoutExpired:
      code = "hangs"
      host.kill()
    NOTES[f"plain Python without a window, {mode}"] = [code, out.read_text().split("\n") if out.exists() else "no output"]
  app = App(exe, work / "home")
  for nr in range(6):
    app.start()
    if nr % 2:
      async with app.client() as c:
        if nr == 1:
          await good(c, "project_import_knxproj", source=str(PROJECT), dest=str(work / "Strg.xknx"))
        else:
          await good(c, "project_open", path=str(work / "Strg.xknx"))
        await good(c, "project_create_group_address", name=f"Strg {nr}")
    process = psutil.Process(app.pid)
    assert app.process and app.process.stdin
    began = time.time()
    app.process.stdin.write("stop\n")
    app.process.stdin.flush()
    gone, alive = psutil.wait_procs([process], 25)
    state = {"seconds": round(time.time() - began, 1), "alive": bool(alive)}
    if alive:
      state["threads"] = process.num_threads()
      state["status"] = process.status()
    with contextlib.suppress(subprocess.TimeoutExpired):
      state["code"] = app.process.wait(3)
    clean = "MCP server stopped" in app.log().split("editor started")[-1]
    check(f"Ctrl+C {nr} ({'project open' if nr % 2 else 'no project'}): ends as it should", clean and not alive, state)
    if app.process.poll() is None:
      app.kill()
      check(f"Ctrl+C {nr}: can be killed at least", app.process.poll() is not None)
    if psutil.pid_exists(app.pid) and alive:
      break
  # The terminal window is closed
  app.start()
  async with app.client() as c:
    await call(c, "project_open", path=str(work / "Strg.xknx"))
  assert app.process and app.process.stdin
  began = time.time()
  app.process.stdin.write("close\n")
  app.process.stdin.flush()
  gone, alive = psutil.wait_procs([psutil.Process(app.pid)], 20)
  NOTES["terminal closed"] = {"seconds": round(time.time() - began, 1), "alive": bool(alive), "clean": "MCP server stopped" in app.log().split("editor started")[-1]}
  check("closing the terminal ends the editor properly", NOTES["terminal closed"]["clean"] and not alive, NOTES["terminal closed"])  # type: ignore[index]
  if alive:
    app.kill()
  # The menu of the tray icon
  tray = App(exe, work / "home-tray")
  tray.web = False
  seconds = tray.start(f"--web=127.0.0.1:{tray.port + 1}", "--web-no-browser")
  user = ctypes.windll.user32
  user.FindWindowW.restype = ctypes.c_void_p
  user.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
  hwnd = user.FindWindowW("XknxEditorTray1", None)
  check("tray icon is there", bool(hwnd), seconds)
  if hwnd:
    user.PostMessageW(hwnd, 0x8001, 0, 0x0205)
    await asyncio.sleep(2)
    screenshot(work / "tray-menu.png")
    for key in (0x26, 0x0D):
      user.keybd_event(key, 0, 0, 0)
      user.keybd_event(key, 0, 2, 0)
      await asyncio.sleep(0.3)
    began = time.time()
    assert tray.process
    with contextlib.suppress(subprocess.TimeoutExpired):
      tray.process.wait(30)
    check("Stop in the tray menu ends the editor", tray.process.poll() == 0 and "MCP server stopped" in tray.log(), (tray.process.poll(), round(time.time() - began, 1)))
  if tray.process and tray.process.poll() is None:
    tray.kill()


def press(*keys: int) -> None:
  """Keys together, as a hand does it (the first ones are held)."""
  import ctypes

  for k in keys:
    ctypes.windll.user32.keybd_event(k, 0, 0, 0)
    time.sleep(0.04)
  for k in reversed(keys):
    ctypes.windll.user32.keybd_event(k, 0, 2, 0)
    time.sleep(0.04)


def click(x: int, y: int) -> None:
  import ctypes

  # Moves as a hand does: without any movement Windows tells the window no new position.
  ctypes.windll.user32.SetCursorPos(x - 3, y + 2)
  time.sleep(0.1)
  ctypes.windll.user32.SetCursorPos(x, y)
  time.sleep(0.3)
  ctypes.windll.user32.mouse_event(2, 0, 0, 0, 0)
  time.sleep(0.1)
  ctypes.windll.user32.mouse_event(4, 0, 0, 0, 0)
  time.sleep(0.3)


async def name_of(app: App) -> str:
  async with app.client() as c:
    for _ in range(60):
      status = await call(c, "project_status")
      if isinstance(status, dict) and status.get("open"):
        break
      await asyncio.sleep(0.5)
    devices = await good(c, "project_list_devices")
    return devices["items"][0]["name"]  # type: ignore[index]


async def typed(exe: list[str], work: Path) -> None:
  """A device name is typed into its field, and the editor is ended without leaving the field."""
  import ctypes

  file = work / "Getippt.xknx"
  ctrl, alt, a, f4, esc, tab, key_s = 0x11, 0x12, 0x41, 0x73, 0x1B, 0x09, 0x53
  window = App(exe, work / "home", web=False)
  window.start()
  async with window.client() as c:
    await good(c, "project_import_knxproj", source=str(PROJECT), dest=str(file))
  await asyncio.sleep(2)
  window.stop()
  user = ctypes.windll.user32
  user.FindWindowW.restype = ctypes.c_void_p
  user.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
  user.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
  expected = ""
  for nr, case in enumerate(("tab", "close button", "alt+f4", "ctrl+s, then close button", "ctrl+s, more text, close button", "minimized, then closed", "escape, then close button", "clicked into the field only")):
    window.start(str(file))
    before = await name_of(window)
    check(f"typed {nr}: name before", before == expected, (before, expected))
    await asyncio.sleep(3)
    word = f"case{nr}"
    click(955, 88)
    if nr != 7:
      press(ctrl, a)
      for letter in word:
        press(ord(letter.upper()))
    if case == "tab":
      press(tab)
    if case.startswith("ctrl+s"):
      press(ctrl, key_s)
      time.sleep(1)
      stored = await name_of(window)
      check(f"typed {nr}: stored right after Ctrl+S", stored == word, stored)
    if "more text" in case:
      word += "xy"
      press(ord("X"))
      press(ord("Y"))
    screenshot(work / f"typed-{nr}.png")
    if case.startswith("escape"):
      press(esc)
    elif nr != 7:
      expected = word
    hwnd = user.FindWindowW(None, next(iter(windows_of(window.pid)), None))
    if case.startswith("minimized"):
      user.ShowWindow(hwnd, 6)
      time.sleep(2)
    began = time.time()
    if case == "alt+f4":
      press(alt, f4)
    else:
      user.PostMessageW(hwnd, 0x10, 0, 0)
    assert window.process
    try:
      code: object = window.process.wait(20)
    except subprocess.TimeoutExpired:
      code = "still running"
      screenshot(work / f"typed-{nr}-hangs.png")
      window.kill()
    check(f"typed {nr} ({case}): ends", code == 0, (code, round(time.time() - began, 1)))
  window.start(str(file))
  check("typed: last name", (last := await name_of(window)) == expected, (last, expected))
  window.stop()

  # The browser UI, ended with Ctrl+C in its terminal while the field is in use
  import httpx
  import websockets

  web = App(exe, work / "home")
  for nr in range(4):
    web.start(str(file))
    await name_of(web)
    at = f"127.0.0.1:{web.port + 1}"
    async with httpx.AsyncClient(base_url=f"http://{at}") as h:
      await h.post("/login", data={"password": PASSWORD}, headers={"Origin": f"http://{at}"})
      cookie = "; ".join(f"{k}={v}" for k, v in h.cookies.items())
    async with websockets.connect(f"ws://{at}/ws", additional_headers={"Cookie": cookie}, origin=f"http://{at}", max_size=None) as ws:

      async def drain(ws=ws) -> None:  # noqa: ANN001
        with contextlib.suppress(Exception):
          while True:
            await ws.recv()

      reading = asyncio.create_task(drain())

      async def send(*events: dict, ws=ws) -> None:  # noqa: ANN001
        for e in events:
          await ws.send(json.dumps([e]))
          await asyncio.sleep(0.15)

      await send({"t": "size", "w": 1024, "h": 745, "r": 1, "z": 1})
      await asyncio.sleep(3)
      word = f"web{nr}"
      await send({"t": "move", "x": 955, "y": 65}, {"t": "button", "b": 0, "d": True}, {"t": "button", "b": 0, "d": False})
      await send({"t": "mods", "c": True, "s": False, "a": False, "m": False}, {"t": "key", "code": "KeyA", "d": True}, {"t": "key", "code": "KeyA", "d": False}, {"t": "mods", "c": False, "s": False, "a": False, "m": False})
      await send({"t": "text", "s": word})
      if nr == 0:
        await send({"t": "key", "code": "Tab", "d": True}, {"t": "key", "code": "Tab", "d": False})
        await asyncio.sleep(1)
        check("web control: name stored with Tab", (got := await name_of(web)) == word, got)
      if nr == 3:
        reading.cancel()
        await ws.close()
        await asyncio.sleep(1)
      code, seconds = web.stop(ctrl_c=True)
      reading.cancel()
    check(f"web {nr}: ends", code == 0 and seconds < 15, (code, seconds))
    web.start(str(file))
    check(f"web {nr}: typed name is there after Ctrl+C{' with the page closed' if nr == 3 else ''}", (got := await name_of(web)) == word, got)
    web.stop(ctrl_c=True)
  NOTES["log"] = window.noise()


async def minimized(exe: list[str], work: Path) -> None:
  """Text is typed into the name field, then the window is minimized or loses the focus."""
  import ctypes

  file = work / "Klein.xknx"
  window = App(exe, work / "home", web=False)
  window.start()
  async with window.client() as c:
    await good(c, "project_import_knxproj", source=str(PROJECT), dest=str(file))
  await asyncio.sleep(2)
  window.stop()
  user = ctypes.windll.user32
  user.FindWindowW.restype = ctypes.c_void_p
  user.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
  user.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
  cases = ("minimize, close at once", "minimize, 0.5 s, close", "minimize, 3 s, close", "minimize, 3 s, restore, tab", "other window in front, 3 s, close", "other window in front, 3 s, back, tab", "minimize, 3 s, restore, close")
  for nr, case in enumerate(cases * 2):
    window.start(str(file))
    await name_of(window)
    await asyncio.sleep(3)
    word = f"m{nr}"
    click(955, 88)
    press(0x11, 0x41)
    for letter in word:
      press(ord(letter.upper()))
    time.sleep(0.5)
    hwnd = user.FindWindowW(None, next(iter(windows_of(window.pid)), None))
    other = None
    if case.startswith("minimize"):
      user.ShowWindow(hwnd, 6)
    else:
      other = subprocess.Popen(["notepad.exe"])
      time.sleep(2)
    time.sleep(0 if "at once" in case else 0.5 if "0.5 s" in case else 3)
    meanwhile = await name_of(window) if "3 s" in case else "-"
    if "restore" in case or "back" in case:
      user.ShowWindow(hwnd, 9)
      time.sleep(1.5)
      if "back" in case:
        click(600, 12)
        time.sleep(0.5)
      screenshot(work / f"min-{nr}.png")
      if "tab" in case:
        press(0x09)
        time.sleep(1)
    user.PostMessageW(hwnd, 0x10, 0, 0)
    assert window.process
    try:
      code: object = window.process.wait(20)
    except subprocess.TimeoutExpired:
      code = "still running"
      window.kill()
    if other:
      subprocess.run(["taskkill", "/F", "/T", "/PID", str(other.pid)], capture_output=True)
      subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"], capture_output=True)
    window.start(str(file))
    last = await name_of(window)
    window.stop()
    check(f"{nr} {case}: typed text kept", last == word and code == 0, {"typed": word, "stored": last, "stored meanwhile": meanwhile, "exit": code})


async def restore(exe: list[str], work: Path) -> None:
  """Minimize and come back: what is typed, the cursor, the layout, work meanwhile, computing time."""
  import ctypes

  import psutil

  file = work / "Zurück Ä.xknx"
  window = App(exe, work / "home", web=False)
  window.start()
  async with window.client() as c:
    await good(c, "project_import_knxproj", source=str(PROJECT), dest=str(file))
  await asyncio.sleep(2)
  window.stop()
  user = ctypes.windll.user32
  user.FindWindowW.restype = ctypes.c_void_p
  user.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
  user.IsIconic.argtypes = [ctypes.c_void_p]
  user.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
  ctrl, a, tab, enter, esc, win, d, m = 0x11, 0x41, 0x09, 0x0D, 0x1B, 0x5B, 0x44, 0x4D

  def handle() -> int:
    return user.FindWindowW(None, next(iter(windows_of(window.pid)), None))

  def write(word: str) -> None:
    for letter in word:
      press(ord(letter.upper()))

  def into_field(word: str) -> None:
    click(955, 88)
    press(ctrl, a)
    write(word)
    time.sleep(0.4)

  def away(seconds: float, how: str = "button") -> bool:
    hwnd = handle()
    if how == "win+d":
      press(win, d)
    elif how == "win+m":
      press(win, m)
    else:
      user.ShowWindow(hwnd, 6)
    time.sleep(seconds)
    gone = bool(user.IsIconic(hwnd))
    user.ShowWindow(hwnd, 9)
    time.sleep(1.5)
    return gone

  async def name() -> str:
    return await name_of(window)

  window.start(str(file))
  await name()
  await asyncio.sleep(3)
  NOTES["graphics"] = [z[:260] for z in window.log().splitlines() if "opengl" in z.lower() or "direct" in z.lower()][-3:]
  screenshot(work / "layout-0-before.png")
  for nr, (how, seconds) in enumerate((("button", 0.5), ("button", 3), ("win+d", 3), ("win+m", 3))):
    into_field(f"a{nr}")
    gone = away(seconds, how)
    screenshot(work / f"back-{nr}.png")
    write("x")
    press(enter)
    time.sleep(1)
    check(f"{how}, {seconds} s: comes back into the field, typing goes on, Enter stores all", (got := await name()) == f"a{nr}x", (got, "was minimized" if gone else "WAS NOT MINIMIZED"))
  into_field("verworfen")
  away(3)
  press(esc)
  press(tab)
  time.sleep(1)
  check("Escape after coming back keeps the old name", (got := await name()) == "a3x", got)
  # Work goes on meanwhile
  into_field("weiter")
  hwnd = handle()
  user.ShowWindow(hwnd, 6)
  time.sleep(2)
  async with window.client() as c:
    began = time.time()
    r1 = await call(c, "project_create_group_address", name="während minimiert")
    r2 = await call(c, "backup_create", comment="minimiert")
    r3 = await call(c, "project_export_knxproj", dest=str(work / "minimiert.knxproj"))
    check("changes, backup and export while minimized", not any(map(failed, (r1, r2, r3))) and bool(user.IsIconic(hwnd)), [round(time.time() - began, 1), str(r1)[:120], str(r2)[:120], str(r3)[:120]])
  process = psutil.Process(window.pid)
  process.cpu_percent()
  time.sleep(6)
  NOTES["cpu minimized"] = process.cpu_percent()
  user.ShowWindow(hwnd, 9)
  time.sleep(1.5)
  press(tab)
  time.sleep(1)
  check("typed text is stored after all that", (got := await name()) == "weiter", got)
  process.cpu_percent()
  time.sleep(6)
  NOTES["cpu shown, idle"] = process.cpu_percent()
  for _ in range(10):
    user.ShowWindow(hwnd, 6)
    time.sleep(0.6)
    user.ShowWindow(hwnd, 9)
    time.sleep(0.6)
  time.sleep(2)
  screenshot(work / "layout-1-after-ten.png")
  # Restored to a smaller window instead of the full screen, then minimized
  user.ShowWindow(hwnd, 1)
  time.sleep(2)
  screenshot(work / "layout-2-smaller.png")
  user.ShowWindow(hwnd, 6)
  time.sleep(2)
  user.ShowWindow(hwnd, 9)
  time.sleep(2)
  screenshot(work / "layout-3-smaller-back.png")
  user.ShowWindow(hwnd, 3)
  time.sleep(2)
  screenshot(work / "layout-4-full-again.png")
  into_field("zuletzt")
  user.ShowWindow(hwnd, 6)
  time.sleep(3)
  user.PostMessageW(hwnd, 0x10, 0, 0)
  assert window.process
  try:
    code: object = window.process.wait(20)
  except subprocess.TimeoutExpired:
    code = "still running"
    screenshot(work / "hangs.png")
    window.kill()
  check("closes from the taskbar while minimized", code == 0, code)
  window.start(str(file))
  check("text typed before is there after closing it minimized", (got := await name()) == "zuletzt", got)
  await asyncio.sleep(3)
  screenshot(work / "layout-5-next-start.png")
  # Started minimized (a shortcut with "Minimized") is another way to the size 0
  user.ShowWindow(handle(), 6)
  time.sleep(1)
  user.PostMessageW(handle(), 0x10, 0, 0)
  try:
    code = window.process.wait(20)
  except subprocess.TimeoutExpired:
    code = "still running"
    window.kill()
  check("closes minimized without a field in use", code == 0, code)
  NOTES["log"] = window.noise()


async def meanwhile(exe: list[str], work: Path) -> None:
  """A name is being typed while an MCP client works, with the window shown and minimized."""
  import ctypes

  file = work / "Neben.xknx"
  window = App(exe, work / "home", web=False)
  window.start()
  async with window.client() as c:
    await good(c, "project_import_knxproj", source=str(PROJECT), dest=str(file))
  await asyncio.sleep(2)
  window.stop()
  user = ctypes.windll.user32
  user.FindWindowW.restype = ctypes.c_void_p
  user.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
  window.start(str(file))
  await name_of(window)
  await asyncio.sleep(3)
  calls = {
    "nothing": None,
    "reading": ("project_status", {}),
    "new group address": ("project_create_group_address", {"name": "nebenbei"}),
    "backup": ("backup_create", {"comment": "nebenbei"}),
    "export": ("project_export_knxproj", {"dest": str(work / "neben.knxproj")}),
  }
  nr = 0
  for small in (False, True):
    for what, tool in calls.items():
      for _ in range(2):
        nr += 1
        word = f"t{nr}"
        click(955, 88)
        press(0x11, 0x41)
        for letter in word:
          press(ord(letter.upper()))
        time.sleep(0.4)
        hwnd = user.FindWindowW(None, next(iter(windows_of(window.pid)), None))
        if small:
          user.ShowWindow(hwnd, 6)
          time.sleep(1.5)
        if tool:
          async with window.client() as c:
            await good(c, tool[0], **tool[1])
        time.sleep(1)
        if small:
          user.ShowWindow(hwnd, 9)
          time.sleep(1.5)
        screenshot(work / f"{nr}-{what.replace(' ', '-')}{'-small' if small else ''}.png")
        at_once = await name_of(window)
        press(0x09)
        time.sleep(1)
        got = await name_of(window)
        check(f"{'minimized' if small else 'shown'}, {what}: typed text kept", got == word, {"typed": word, "stored before Tab": at_once, "after Tab": got})
  window.stop()
  NOTES["log"] = window.noise()


async def once(exe: list[str], work: Path) -> None:
  """What was different when a name was lost once: Escape and Tab before, a long time, all calls together."""
  import ctypes

  file = work / "Einmal.xknx"
  window = App(exe, work / "home", web=False)
  window.start()
  async with window.client() as c:
    await good(c, "project_import_knxproj", source=str(PROJECT), dest=str(file))
  await asyncio.sleep(2)
  window.stop()
  user = ctypes.windll.user32
  user.FindWindowW.restype = ctypes.c_void_p
  user.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
  window.start(str(file))
  await name_of(window)
  await asyncio.sleep(3)

  def write(word: str) -> None:
    click(955, 88)
    press(0x11, 0x41)
    for letter in word:
      press(ord(letter.upper()))
    time.sleep(0.4)

  nr = 0
  for escape, long, calls, small in (
    (True, False, False, False),
    (True, False, False, True),
    (False, True, False, True),
    (False, False, True, True),
    (True, True, True, True),
    (True, True, True, False),
  ):
    for _ in range(4):
      nr += 1
      hwnd = user.FindWindowW(None, next(iter(windows_of(window.pid)), None))
      if escape:
        write("verworfen")
        if small:
          user.ShowWindow(hwnd, 6)
          time.sleep(3)
          user.ShowWindow(hwnd, 9)
          time.sleep(1.5)
        press(0x1B)
        press(0x09)
        time.sleep(1)
        await name_of(window)
      word = f"weiter{nr}"
      write(word)
      screenshot(work / f"{nr}-typed.png")
      if small:
        user.ShowWindow(hwnd, 6)
        time.sleep(2)
      if calls:
        async with window.client() as c:
          await good(c, "project_create_group_address", name="nebenbei")
          await good(c, "backup_create", comment="nebenbei")
          await good(c, "project_export_knxproj", dest=str(work / f"{nr}.knxproj"))
      if long:
        time.sleep(8)
      if small:
        user.ShowWindow(hwnd, 9)
        time.sleep(1.5)
      screenshot(work / f"{nr}-back.png")
      press(0x09)
      time.sleep(1)
      got = await name_of(window)
      check(f"escape before {escape}, long {long}, calls {calls}, minimized {small}", got == word, {"typed": word, "stored": got})
  window.stop()
  NOTES["log"] = window.noise()


async def reacts(exe: list[str], work: Path) -> None:
  """Does the window take a click and keys every time after it came back from minimized?"""
  import ctypes
  from ctypes import wintypes

  file = work / "Reagiert.xknx"
  window = App(exe, work / "home", web=False)
  window.start()
  async with window.client() as c:
    await good(c, "project_import_knxproj", source=str(PROJECT), dest=str(file))
  await asyncio.sleep(2)
  window.stop()
  user = ctypes.windll.user32
  for f in ("FindWindowW", "GetForegroundWindow", "WindowFromPoint"):
    getattr(user, f).restype = ctypes.c_void_p
  user.WindowFromPoint.argtypes = [wintypes.POINT]
  user.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
  user.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
  user.GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]

  def title(hwnd: int | None) -> str:
    text, kind = ctypes.create_unicode_buffer(200), ctypes.create_unicode_buffer(200)
    user.GetWindowTextW(hwnd, text, 200)
    user.GetClassNameW(hwnd, kind, 200)
    return f"{text.value} [{kind.value}]"

  window.start(str(file))
  await name_of(window)
  await asyncio.sleep(3)
  lost = 0
  end = time.time() + 700
  for nr in range(200):
    if lost >= 3 or time.time() > end:
      break
    how = "minimized before"
    hwnd = user.FindWindowW(None, next(iter(windows_of(window.pid)), None))
    if True:
      user.ShowWindow(hwnd, 6)
      time.sleep(1)
      user.ShowWindow(hwnd, 9)
      time.sleep(1.5)
      press(0x09)
      time.sleep(0.5)
      await name_of(window)
    front = title(user.GetForegroundWindow())
    click(955, 88)
    after = title(user.GetForegroundWindow())
    there = title(user.WindowFromPoint(wintypes.POINT(955, 88)))
    press(0x11, 0x41)
    word = f"n{nr}"
    for letter in word:
      press(ord(letter.upper()))
    time.sleep(0.4)
    press(0x09)
    time.sleep(0.8)
    got = await name_of(window)
    ok = got == word
    detail = {"typed": word, "stored": got, "in front before": front, "in front after the click": after, "at the point": there}
    detail["at"] = round(time.time(), 1)
    if not ok:
      lost += 1
      screenshot(work / f"lost-{nr}.png")
      click(955, 88)
      press(0x11, 0x41)
      press(ord("Z"))
      press(0x09)
      time.sleep(0.8)
      detail["a second try"] = await name_of(window)
    check(f"{nr} {how}", ok, detail)
  window.stop()
  NOTES["lost"] = lost
  NOTES["log"] = window.noise()


async def held(exe: list[str], work: Path) -> None:
  """Keys and clicks right after Ctrl+S, and while an MCP client opens a project that is not there."""
  import ctypes
  import random

  file = work / "Halten.xknx"
  window = App(exe, work / "home", web=False)
  window.start()
  async with window.client() as c:
    await good(c, "project_import_knxproj", source=str(PROJECT), dest=str(file))
  await asyncio.sleep(2)
  window.stop()
  user = ctypes.windll.user32
  user.FindWindowW.restype = ctypes.c_void_p
  user.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
  rng = random.Random(int(os.environ.get("XKNX_SEED", "1")))
  window.start(str(file))
  await name_of(window)
  await asyncio.sleep(3)

  async def both(c: object) -> tuple[str, str]:
    d = (await good(c, "project_list_devices"))["items"][0]  # type: ignore[index]
    d = await good(c, "project_get_device", node_id=d["node_id"])
    return d["name"], d["description"]  # type: ignore[index,return-value]

  def hit(key: int, down: float = 0.01) -> None:
    user.keybd_event(key, 0, 0, 0)
    time.sleep(down)
    user.keybd_event(key, 0, 2, 0)

  def write(word: str, gap: float) -> None:
    for letter in word:
      hit(ord(letter.upper()))
      time.sleep(gap)

  def save() -> None:
    user.keybd_event(0x11, 0, 0, 0)
    time.sleep(0.02)
    hit(0x53, 0.03)
    time.sleep(0.01)
    user.keybd_event(0x11, 0, 2, 0)

  def fresh(word: str) -> None:
    click(955, 88)
    press(0x11, 0x41)
    write(word, 0.03)
    time.sleep(0.3)

  def button(x: int, y: int) -> None:
    user.SetCursorPos(x - 2, y + 1)
    time.sleep(0.02)
    user.SetCursorPos(x, y)
    time.sleep(0.02)
    user.mouse_event(2, 0, 0, 0, 0)
    time.sleep(0.05)
    user.mouse_event(4, 0, 0, 0, 0)

  async with window.client() as c:
    # Where the description is
    place = 0
    for y in range(104, 260, 8):
      click(955, y)
      press(0x11, 0x41)
      write("probe", 0.03)
      press(0x09)
      time.sleep(0.6)
      if (await both(c))[1] == "probe":
        place = y
        break
      press(0x1B)
    check("the description field was found", bool(place), place)
    screenshot(work / "found.png")
    wrong: dict[str, list] = {}
    rounds: dict[str, int] = {}
    end = time.time() + 420
    nr = 0
    while time.time() < end and nr < 400:
      nr += 1
      kind = ("letters after Ctrl+S", "click after Ctrl+S", "letters, failed switch", "click, failed switch", "Ctrl+S twice")[nr % 5]
      if kind.startswith("click") and not place:
        continue
      gap = rng.choice((0.0, 0.01, 0.03, 0.08))
      word = f"r{nr}"
      # Another description than the round before
      click(955, place)
      press(0x11, 0x41)
      write("old", 0.03)
      press(0x09)
      fresh(word)
      want = [word, "old"]
      if kind == "letters after Ctrl+S":
        save()
        time.sleep(gap)
        write("abcdefgh", gap)
        want[0] += "abcdefgh"
      elif kind == "Ctrl+S twice":
        save()
        time.sleep(gap)
        write("abc", gap)
        save()
        write("defgh", gap)
        want[0] += "abcdefgh"
      elif kind == "click after Ctrl+S":
        save()
        time.sleep(rng.random() * 0.15)
        button(955, place)
        time.sleep(0.02)
        press(0x11, 0x41)
        write("new", gap)
        want[1] = "new"
      else:
        opening = asyncio.create_task(call(c, "project_open", path=str(work / "none.xknx")))
        await asyncio.sleep(rng.random() * 0.03)

        def meanwhile(kind: str = kind, gap: float = gap) -> None:
          if kind.startswith("letters"):
            write("abcdefgh", gap)
          else:
            time.sleep(rng.random() * 0.1)
            button(955, place)
            time.sleep(0.02)
            press(0x11, 0x41)
            write("new", gap)

        await asyncio.to_thread(meanwhile)
        if kind.startswith("letters"):
          want[0] += "abcdefgh"
        else:
          want[1] = "new"
        answer = await opening
        if not failed(answer):
          check(f"{nr}: the switch fails", False, answer)
      time.sleep(0.5)
      press(0x09)
      time.sleep(0.6)
      got = list(await both(c))
      rounds[kind] = rounds.get(kind, 0) + 1
      if got != want:
        wrong.setdefault(kind, []).append({"round": nr, "gap": gap, "want": want, "got": got})
        screenshot(work / f"wrong-{nr}.png")
    for kind, count in rounds.items():
      check(f"{kind}: {count} rounds", not wrong.get(kind), wrong.get(kind, [])[:8])
  NOTES["rounds"] = rounds
  # Closed right after Ctrl+S and more letters
  for nr in range(8):
    word = f"z{nr}"
    fresh(word)
    save()
    write("abcdef", (0.0, 0.01, 0.03, 0.06)[nr % 4])
    hwnd = user.FindWindowW(None, next(iter(windows_of(window.pid)), None))
    user.PostMessageW(hwnd, 0x10, 0, 0)
    assert window.process
    try:
      code: object = window.process.wait(20)
    except subprocess.TimeoutExpired:
      code = "still running"
      window.kill()
    window.start(str(file))
    got = await name_of(window)
    await asyncio.sleep(3)
    check(f"closed after Ctrl+S and more letters {nr}", got == word + "abcdef" and code == 0, {"want": word + "abcdef", "got": got, "exit": code})
  window.stop()
  NOTES["log"] = window.noise()


async def tabbed(exe: list[str], work: Path) -> None:
  """Keys and clicks right after Ctrl+S, then Tab: is the text stored, late or never? And without Ctrl+S."""
  import ctypes
  import random

  file = work / "Tab.xknx"
  window = App(exe, work / "home", web=False)
  window.start()
  async with window.client() as c:
    await good(c, "project_import_knxproj", source=str(PROJECT), dest=str(file))
  await asyncio.sleep(2)
  window.stop()
  user = ctypes.windll.user32
  user.FindWindowW.restype = ctypes.c_void_p
  user.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
  rng = random.Random(int(os.environ.get("XKNX_SEED", "1")))
  window.start(str(file))
  await name_of(window)
  await asyncio.sleep(3)

  async def both(c: object) -> tuple[str, str]:
    d = (await good(c, "project_list_devices"))["items"][0]  # type: ignore[index]
    d = await good(c, "project_get_device", node_id=d["node_id"])
    return d["name"], d["description"]  # type: ignore[index,return-value]

  def hit(key: int, down: float = 0.01) -> None:
    user.keybd_event(key, 0, 0, 0)
    time.sleep(down)
    user.keybd_event(key, 0, 2, 0)

  def write(word: str, gap: float) -> None:
    for letter in word:
      hit(ord(letter.upper()))
      time.sleep(gap)

  def save() -> None:
    user.keybd_event(0x11, 0, 0, 0)
    time.sleep(0.02)
    hit(0x53, 0.03)
    time.sleep(0.01)
    user.keybd_event(0x11, 0, 2, 0)

  def fresh(word: str) -> None:
    click(955, 88)
    press(0x11, 0x41)
    write(word, 0.03)
    time.sleep(0.3)

  def button(x: int, y: int) -> None:
    user.SetCursorPos(x - 2, y + 1)
    time.sleep(0.02)
    user.SetCursorPos(x, y)
    time.sleep(0.02)
    user.mouse_event(2, 0, 0, 0, 0)
    time.sleep(0.05)
    user.mouse_event(4, 0, 0, 0, 0)

  async with window.client() as c:
    # Where the description is
    place = 0
    for y in range(104, 260, 8):
      click(955, y)
      press(0x11, 0x41)
      write("probe", 0.03)
      press(0x09)
      time.sleep(0.6)
      if (await both(c))[1] == "probe":
        place = y
        break
      press(0x1B)
    check("the description field was found", bool(place), place)
    screenshot(work / "found.png")
    wrong: dict[str, list] = {}
    rounds: dict[str, int] = {}
    end = time.time() + 840
    nr = 0
    while time.time() < end and nr < 900:
      nr += 1
      kind = ("letters after Ctrl+S", "letters, control", "click after Ctrl+S", "click, control")[nr % 4]
      if kind.startswith("click") and not place:
        continue
      gap = rng.choice((0.0, 0.01, 0.03, 0.08))
      word = f"r{nr}"
      # Another description than the round before
      click(955, place)
      press(0x11, 0x41)
      write("old", 0.03)
      press(0x09)
      fresh(word)
      want = [word, "old"]
      if kind.startswith("letters"):
        if "control" not in kind:
          save()
        time.sleep(gap)
        write("abcdefgh", gap)
        want[0] += "abcdefgh"
      elif kind == "Ctrl+S twice":
        save()
        time.sleep(gap)
        write("abc", gap)
        save()
        write("defgh", gap)
        want[0] += "abcdefgh"
      elif kind.startswith("click"):
        if "control" not in kind:
          save()
        time.sleep(rng.random() * 0.15)
        button(955, place)
        time.sleep(0.02)
        press(0x11, 0x41)
        write("new", gap)
        want[1] = "new"
      else:
        opening = asyncio.create_task(call(c, "project_open", path=str(work / "none.xknx")))
        await asyncio.sleep(rng.random() * 0.03)

        def meanwhile(kind: str = kind, gap: float = gap) -> None:
          if kind.startswith("letters"):
            write("abcdefgh", gap)
          else:
            time.sleep(rng.random() * 0.1)
            button(955, place)
            time.sleep(0.02)
            press(0x11, 0x41)
            write("new", gap)

        await asyncio.to_thread(meanwhile)
        if kind.startswith("letters"):
          want[0] += "abcdefgh"
        else:
          want[1] = "new"
        answer = await opening
        if not failed(answer):
          check(f"{nr}: the switch fails", False, answer)
      time.sleep(0.5)
      press(0x09)
      time.sleep(0.6)
      got = list(await both(c))
      rounds[kind] = rounds.get(kind, 0) + 1
      if got != want:
        lost_at = round(time.time(), 2)
        screenshot(work / f"wrong-{nr}.png")
        time.sleep(2)
        later = list(await both(c))
        press(0x09)
        time.sleep(0.8)
        again = list(await both(c))
        wrong.setdefault(kind, []).append({"round": nr, "gap": gap, "want": want, "got": got, "2 s later": later, "after another Tab": again, "at": lost_at})
    for kind, count in rounds.items():
      check(f"{kind}: {count} rounds", not wrong.get(kind), wrong.get(kind, [])[:8])
  NOTES["rounds"] = rounds
  # Closed after Ctrl+S and more letters, at once or a moment later
  results: dict[str, list] = {}
  for nr in range(0):
    word, pause = f"z{nr}", (0.0, 0.1, 0.2, 0.4)[nr % 4]
    fresh(word)
    save()
    write("abcdef", 0.0)
    time.sleep(pause)
    hwnd = user.FindWindowW(None, next(iter(windows_of(window.pid)), None))
    user.PostMessageW(hwnd, 0x10, 0, 0)
    assert window.process
    with contextlib.suppress(subprocess.TimeoutExpired):
      window.process.wait(20)
    window.start(str(file))
    results.setdefault(str(pause), []).append((await name_of(window)) == word + "abcdef")
    await asyncio.sleep(3)
  NOTES["closed after a pause"] = results
  window.stop()
  NOTES["log"] = window.noise()


SCENARIOS = {f.__name__: f for f in (flow, window, nogl, crash, locked, paths, two, installer, ctrlc, typed, minimized, restore, meanwhile, once, reacts, held, tabbed)}


def watch_cpu(to: Path) -> None:
  """Every second: which programs use the processor, and how long the disk was busy."""
  import psutil

  known: dict[int, psutil.Process] = {}
  with to.open("w", encoding="utf-8", buffering=1) as out:
    while True:
      for p in psutil.process_iter():
        known.setdefault(p.pid, p)
      used = []
      for pid, p in list(known.items()):
        try:
          used.append((p.cpu_percent(), p.name(), pid))
        except psutil.Error:
          known.pop(pid)
      used.sort(reverse=True)
      disk = psutil.disk_io_counters()
      out.write(json.dumps([round(time.time(), 1), psutil.cpu_percent(), [u for u in used if u[1] != "System Idle Process"][:5], disk and [disk.read_bytes >> 20, disk.write_bytes >> 20]]) + "\n")
      time.sleep(1)


def main() -> int:
  name, exe, work = sys.argv[1], sys.argv[2].split("|"), Path(sys.argv[3]).resolve() / sys.argv[1]
  shutil.rmtree(work, ignore_errors=True)
  work.mkdir(parents=True)
  import threading

  threading.Thread(target=watch_cpu, args=(work.parent / "cpu.json.md",), daemon=True).start()
  time.sleep(float(os.environ.get("XKNX_WAIT") or 0))
  began = time.time()
  try:
    asyncio.run(asyncio.wait_for(SCENARIOS[name](exe, work), 1700))
  except BaseException:
    check("the scenario ran to its end", False, traceback.format_exc()[-1400:])
  bad = [x for x in CHECKS if not x[1]]
  text = [f"## {name}: {len(CHECKS) - len(bad)} ok, {len(bad)} failed ({time.time() - began:.0f} s)", ""]
  text += [f"- FAIL {n}: `{d}`" for n, _, d in bad] + ["", "```json", json.dumps(NOTES, indent=1, ensure_ascii=False), "```", ""]
  (work.parent / f"{name}.json").write_text(json.dumps({"checks": CHECKS, "notes": NOTES}, indent=1, ensure_ascii=False), "utf-8")
  (work.parent / f"{name}.md").write_text("\n".join(text), "utf-8")
  sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
  print("\n".join(text), flush=True)
  if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
    with open(summary, "a", encoding="utf-8") as f:
      f.write("\n".join(text) + "\n")
  # Nothing this test started stays behind.
  for app in App.all:
    if app.process and app.process.poll() is None:
      app.kill()
  sys.stdout.flush()
  os._exit(1 if bad else 0)


if __name__ == "__main__":
  main()
