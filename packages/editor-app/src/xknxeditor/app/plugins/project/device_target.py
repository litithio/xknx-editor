"""The device of the open project that something is meant for."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from xknxeditor.app.device import Device
    from xknxeditor.app.plugins.project.service import ProjectService


@dataclass(frozen=True)
class DeviceTarget:
    """A device as it was when something was asked for it. What waits, runs or asks meanwhile
    checks with it that the project still has that device, at the same address and with the same
    application. Save As changes none of that (``ProjectService.download_generation``). The
    serial number is left out, as reads and downloads can update the stored one."""

    session: int
    node_id: int
    address: str
    app_id: str | None

    @classmethod
    def capture(cls, project: ProjectService, device: Device) -> DeviceTarget:
        return cls(
            project.download_generation,
            device.node_id,
            device.individual_address,
            device.app.id if device.app else None,
        )

    def matches(self, project: ProjectService) -> bool:
        device = project.find_device_by_node_id(self.node_id)
        return device is not None and self == self.capture(project, device)
