"""A Pi with USB sticks, for the tests of the backup and for trying the page: every stick is a folder. „Mounted“, it takes the
place of the mount point, as a real one does; what lsblk says about it is made up (like util-linux 2.41 on Debian 13)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import install  # noqa: E402

SYSTEM_DISK = {"name": "sda", "path": "/dev/sda", "type": "disk", "size": 64000000000, "fstype": None, "uuid": None,
               "label": None, "vendor": "Muster  ", "model": "Laufwerk 64", "tran": "usb", "rm": True, "ro": False,
               "parttype": None, "mountpoints": [None], "children": [
                   {"name": "sda1", "path": "/dev/sda1", "type": "part", "size": 536870912, "fstype": "vfat", "uuid": "AAAA-0001",
                    "label": "bootfs", "vendor": None, "model": None, "tran": None, "rm": True, "ro": False, "parttype": "0xc",
                    "mountpoints": ["/boot/firmware"]},
                   {"name": "sda2", "path": "/dev/sda2", "type": "part", "size": 63400000000, "fstype": "ext4",
                    "uuid": "00000000-1111-2222-3333-444444444444", "label": "rootfs", "vendor": None, "model": None,
                    "tran": None, "rm": True, "ro": False, "parttype": "0x83", "mountpoints": ["/var/lib/holitherm", "/"]}]}
CARD = {"name": "mmcblk0", "path": "/dev/mmcblk0", "type": "disk", "size": 31914983424, "fstype": None, "uuid": None,
        "label": None, "vendor": None, "model": None, "tran": "mmc", "rm": False, "ro": False, "parttype": None,
        "mountpoints": [None]}


def stick(letter: str = "b", number: str | None = "1A2B-3C4D", kind: str | None = "vfat", **more) -> dict:
    """What lsblk says about a stick with one partition. more: other values of that partition – vendor and model: the stick's."""
    disk = {**CARD, "name": f"sd{letter}", "path": f"/dev/sd{letter}", "size": 30752636928,
            "vendor": more.pop("vendor", "SanDisk "), "model": more.pop("model", "Ultra"), "tran": "usb", "rm": True}
    part = {**disk, "name": f"sd{letter}1", "path": f"/dev/sd{letter}1", "type": "part", "size": 30751588352, "fstype": kind,
            "uuid": number, "label": None, "vendor": None, "model": None, "tran": None, "parttype": "0xc", **more}
    return {**disk, "children": [part]}


class UsbPi(install.DryRun):
    def __init__(self) -> None:
        super().__init__()
        self.disks: list[dict] = [SYSTEM_DISK]
        self.folders: dict[str, Path] = {}   # device -> what is on it
        self.mounted: dict[Path, str] = {}   # where -> device
        self.refuses: dict[str, str] = {}    # device or mode („ro“) -> why it cannot be mounted
        self.busy = False                    # it cannot be unmounted

    def plug(self, folder: Path, **more) -> dict:
        """A stick into the Pi. Returns what lsblk says about its partition."""
        folder.mkdir(parents=True, exist_ok=True)
        disk = stick(**more)
        self.disks.append(disk)
        self.folders[disk["children"][0]["path"]] = folder
        return disk["children"][0]

    def pull(self) -> None:
        del self.disks[1:]

    def run(self, *cmd: str, **more) -> str:
        super().run(*cmd, **more)
        return json.dumps({"blockdevices": self.disks}) if cmd[0] == "lsblk" else ""

    def mount(self, device: str, kind: str, at: Path, options: str) -> None:
        self.commands.append(("mount", device, kind, options))
        why = self.refuses.get(device) or self.refuses.get(options.partition(",")[0])
        if why:
            raise install.CommandError(f"mount {device}", why)
        at.rmdir()   # nothing may lie there
        self.folders[device].rename(at)
        self.mounted[at] = device

    def unmount(self, at: Path) -> None:
        self.commands.append(("umount",))
        at.rename(self.folders[self.mounted.pop(at)])
        at.mkdir(mode=0o700)
        if self.busy:
            raise install.CommandError(f"umount {at}", "target is busy.")
