"""Keep libraries, the application and MCP independent of their callers."""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_APP = _ROOT / "packages/editor-app/src/xknxeditor/app"
_MCP = _ROOT / "apps/editor-mcp/src/editor_mcp"
_GUI = _ROOT / "apps/editor-gui/src/editor_gui"


def _sources(root: Path) -> list[Path]:
    return sorted(
        path
        for path in root.rglob("*.py")
        if "tests" not in path.parts and path.name != "conftest.py"
    )


@pytest.mark.parametrize(
    ("root", "blocked"),
    [
        (_APP, ("editor_gui", "editor_mcp", "imgui_bundle")),
        (_MCP, ("editor_gui", "imgui_bundle")),
    ],
)
def test_editor_imports(root: Path, blocked: tuple[str, ...]) -> None:
    """Check type-only imports as well as modules imported when the package loads."""
    modules: list[str] = []
    for path in _sources(root):
        for node in ast.walk(ast.parse(path.read_bytes())):
            if isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                imports = [node.module or ""]
            else:
                continue
            for name in imports:
                assert name.partition(".")[0] not in blocked, (
                    f"{path}:{node.lineno}: {name}"
                )
        src = root.parents[1] if root == _APP else root.parent
        modules.append(
            ".".join(path.relative_to(src).with_suffix("").parts).removesuffix(
                ".__init__"
            )
        )
    code = """
import sys
from importlib import import_module

for name in sys.argv[1:]:
    sys.modules[name] = None
for name in sys.stdin.read().splitlines():
    import_module(name)
"""
    subprocess.run(
        [sys.executable, "-I", "-c", code, *blocked],
        input="\n".join(modules),
        text=True,
        check=True,
        timeout=300,
    )


def test_core_imports() -> None:
    forbidden = ("editor_gui", "editor_mcp", "imgui_bundle", "xknxeditor.app")
    for package in (_ROOT / "packages").glob("*/src/xknxeditor"):
        if package == _APP.parent:
            continue
        for path in _sources(package):
            source = path.read_bytes()
            if not any(name.encode() in source for name in (*forbidden, "import app")):
                continue
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [f"{node.module}.{alias.name}" for alias in node.names]
                else:
                    continue
                for name in names:
                    assert not any(
                        name == prefix or name.startswith(prefix + ".")
                        for prefix in forbidden
                    ), f"{path}:{node.lineno}: {name}"


def test_services_import_without_imgui() -> None:
    """The browser wake hook can be used before the first window opens."""
    code = """
import sys

sys.modules["imgui_bundle"] = None
sys.modules["editor_gui.strings"] = None
from xknxeditor.app.concurrency import MainThreadExecutor
from editor_gui.web import wake_frame

wake_frame()
"""
    subprocess.run([sys.executable, "-I", "-c", code], check=True, timeout=30)


def test_translation_imports() -> None:
    """Shared messages only need the standard library and the translator."""
    for path in (_APP / "i18n.py", _APP / "messages.py", _APP / "widgets/messages.py"):
        for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                assert not node.level
                modules = [node.module or ""]
            else:
                continue
            for module in modules:
                assert module.partition(".")[0] in sys.stdlib_module_names or (
                    path.name == "messages.py" and module == "xknxeditor.app.i18n"
                ), f"{path}:{node.lineno}: unexpected translation dependency {module}"


def test_plugin_packages_defer_panels() -> None:
    """Importing a service runs its package initializer before the service module."""
    code = """
import sys
from importlib import import_module

for name in sys.argv[1:]:
    package = f"editor_gui.plugins.{name}"
    import_module(package)
    assert package + ".plugin" not in sys.modules, package
"""
    subprocess.run(
        [
            sys.executable,
            "-c",
            code,
            *sorted(
                path.parent.name for path in (_GUI / "plugins").glob("*/plugin.py")
            ),
        ],
        check=True,
        timeout=30,
    )


def test_runtime_edits_project_without_ui(tmp_path: Path) -> None:
    code = """
import os
import sys
from pathlib import Path

os.environ["XDG_DATA_HOME"] = os.environ["WIN_PD_OVERRIDE_LOCAL_APPDATA"] = os.getcwd()

sys.modules["imgui_bundle"] = None
sys.modules["editor_gui"] = None
from xknxeditor.app.plugins.monitor import persistence
from xknxeditor.app.settings import save_settings
from xknxeditor.app.runtime import RuntimeHooks, RuntimeOptions, build_runtime
from xknxeditor.app.runtime.projects import ProjectFiles
from xknxeditor.prod import MasterData
from xknxeditor.proj.core.addressing import GroupAddressStyle

master = MasterData(None)
save_settings("monitor", {"persist": True})
runtime = build_runtime(
    Path("catalog.xknxcatalog"),
    RuntimeHooks(),
    options=RuntimeOptions(home_assistant=True),
    master=master,
)
try:
    assert "editor_mcp" not in sys.modules
    from editor_mcp import McpServerPlugin
    from editor_mcp.settings import McpSettings
    config = McpSettings(managed_endpoint=("localhost", 41000))
    mcp = McpServerPlugin.attach(runtime, config)
    assert config.host == "localhost"
    assert config.port == "41000"
    ctx = mcp._context()
    assert ctx.live_connection is runtime.connection_session.controller
    assert ctx.api is runtime.api and ctx.run_on_ui == runtime.executor.run
    assert ctx.monitor is runtime.monitor and ctx.keyring is runtime.keyring
    assert ctx.backups is runtime.backups and ctx.recover is runtime.recover
    assert ctx.home_assistant is runtime.home_assistant
    config.set_discovery("search")
    assert ctx.tool_discovery() == "search"
    assert runtime.connection.master is master
    assert runtime.connection.load_master is None
    assert runtime.api.operations is runtime.operations
    assert runtime.api.main_thread is runtime.executor
    files = ProjectFiles(runtime.project)
    files.new(Path("home.xknx"), GroupAddressStyle.THREE_LEVEL)
    assert runtime.project.create_group_address("1/1/1", "Kitchen") is not None
    files.close()
    assert not runtime.project.is_open
    files.open(Path("home.xknx"))
    assert [ga.name for ga in runtime.project.group_addresses] == ["Kitchen"]
    assert runtime.connection.project_device("1.1.1") is None
    runtime.executor.submit(lambda: runtime.api.notify("Saved"))
    runtime.tick()
    raw = bytes.fromhex("2900BCE0102F1820010081")
    runtime.connection.dispatch_raw_cemi(raw)
    guid = runtime.project.ensure_guid()
    runtime.api.tell_refused("Busy")
    assert [r.event for r in runtime.log.get_records()][-2:] == ["Saved", "Busy"]
finally:
    runtime.close()
assert not runtime.project.is_open
records = persistence.load(persistence.group_file(guid, "home"))
assert [r.raw for r in records if r.raw] == [raw]
assert not [m for m in sys.modules if m.startswith("editor_gui.") and
            (m.startswith("editor_gui.widgets") or "ui" in m.split("."))]
"""
    subprocess.run([sys.executable, "-c", code], cwd=tmp_path, check=True, timeout=30)
