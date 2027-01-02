"""Whether the project still has the device something was asked for."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from xknxeditor.app.plugins.project.device_target import DeviceTarget


def _project() -> tuple[Any, Any]:
    device = SimpleNamespace(
        node_id=7,
        name="Switch",
        individual_address="1.1.7",
        app=SimpleNamespace(id="M-0001"),
    )
    project = SimpleNamespace(
        generation=1,
        download_generation=1,
        path=Path("house.xknx"),
        devices=[device],
    )
    project.find_device_by_node_id = lambda node_id: next(
        (d for d in project.devices if d.node_id == node_id), None
    )
    return project, device


@pytest.mark.parametrize(
    "change", ["address", "application", "no application", "removed", "project"]
)
def test_another_device_does_not_match(change: str) -> None:
    project, device = _project()
    target = DeviceTarget.capture(project, device)
    assert target.matches(project)
    match change:
        case "address":
            device.individual_address = "1.1.8"
        case "application":
            device.app.id = "M-0002"
        case "no application":
            device.app = None
        case "removed":
            project.devices.clear()
        case _:
            project.download_generation = 2
    assert not target.matches(project)


def test_the_device_still_matches_after_save_as_or_another_name() -> None:
    project, device = _project()
    target = DeviceTarget.capture(project, device)
    project.generation = 2
    device.name = "Hall"
    assert target.matches(project)
