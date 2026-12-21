# pyinstaller packaging/corium.spec   ->   dist/Corium
from iumkit.packaging import build

# What the modules import: Corium runs them inside itself, so it has to have it (the same list is the extra `modules` in pyproject.toml)
NEEDS = ("comtypes", "psutil", "winrt.system",
         "winrt.windows.applicationmodel", "winrt.windows.applicationmodel.datatransfer", "winrt.windows.data.xml.dom", "winrt.windows.devices.bluetooth",
         "winrt.windows.devices.enumeration", "winrt.windows.devices.radios", "winrt.windows.devices.wifi", "winrt.windows.foundation",
         "winrt.windows.foundation.collections", "winrt.windows.media", "winrt.windows.media.control", "winrt.windows.networking",
         "winrt.windows.networking.connectivity", "winrt.windows.security.credentials", "winrt.windows.storage.streams", "winrt.windows.ui.notifications",
         "winrt.windows.ui.notifications.management")

build("corium", SPECPATH, extra=NEEDS)
