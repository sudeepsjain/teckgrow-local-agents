"""What is this machine? CPU, memory, graphics (GPU), neural processor (NPU), power.

Windows only for now: one PowerShell query, read-only. On other systems we report
what Python can see and say the rest is unsupported.
"""
from __future__ import annotations

import json
import os
import platform
import re
import subprocess

PS = r"""
$ErrorActionPreference = 'SilentlyContinue'
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$cs  = Get-CimInstance Win32_ComputerSystem
$gpus = @(Get-CimInstance Win32_VideoController | ForEach-Object {
  [pscustomobject]@{ name = $_.Name; vendor = $_.AdapterCompatibility; driver = $_.DriverVersion; pnp = $_.PNPDeviceID }
})
# Dedicated memory, from the display driver's registry entry (Win32_VideoController caps it at 4 GB)
$mem = @{}
Get-ChildItem 'HKLM:\SYSTEM\ControlSet001\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}' |
  ForEach-Object { $p = Get-ItemProperty $_.PSPath; if ($p.DriverDesc -and $p.'HardwareInformation.qwMemorySize') { $mem[$p.DriverDesc] = [int64]$p.'HardwareInformation.qwMemorySize' } }
foreach ($g in $gpus) { $g | Add-Member -NotePropertyName vram_bytes -NotePropertyValue $mem[$g.name] }
$npus = @(Get-PnpDevice -PresentOnly | Where-Object {
  $_.Class -eq 'ComputeAccelerator' -or $_.FriendlyName -cmatch '\bNPU\b|AI Boost|Neural Process|Hexagon'
} | ForEach-Object {
  $drv = (Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName 'DEVPKEY_Device_DriverVersion').Data
  [pscustomobject]@{ name = $_.FriendlyName; manufacturer = $_.Manufacturer; status = $_.Status; driver = $drv }
})
$bat = Get-CimInstance -Namespace root\wmi -ClassName BatteryStatus | Select-Object -First 1
[pscustomobject]@{
  cpu = [pscustomobject]@{ name = $cpu.Name.Trim(); cores = $cpu.NumberOfCores; threads = $cpu.NumberOfLogicalProcessors; vendor = $cpu.Manufacturer }
  ram_bytes = $cs.TotalPhysicalMemory
  gpus = $gpus
  npus = $npus
  battery = if ($bat) { [pscustomobject]@{ present = $true; on_battery = (-not $bat.PowerOnline) } } else { [pscustomobject]@{ present = $false; on_battery = $false } }
  os = (Get-CimInstance Win32_OperatingSystem).Caption
} | ConvertTo-Json -Depth 5 -Compress
"""


def _vendor(text: str) -> str:
    t = (text or "").lower()
    for key, name in (("nvidia", "NVIDIA"), ("advanced micro", "AMD"), ("amd", "AMD"), ("radeon", "AMD"),
                      ("intel", "Intel"), ("qualcomm", "Qualcomm"), ("snapdragon", "Qualcomm"),
                      ("microsoft", "Microsoft")):
        if key in t:
            return name
    return "unknown"


def _gpu_kind(name: str, vendor: str) -> str:
    n = name.lower()
    if vendor == "NVIDIA" or re.search(r"\brx\s?\d{3,4}|\barc\s?[ab]\d{3}|radeon pro", n):
        return "discrete"
    if vendor == "Microsoft" or "basic display" in n or "remote" in n:
        return "none"   # software adapters
    return "integrated"


def _npu_support(npu: dict, cpu_name: str) -> dict:
    """Which runtime could use this NPU. Only AMD XDNA 2 is supported in this version."""
    vendor = _vendor(f"{npu.get('manufacturer')} {npu.get('name')}")
    if vendor == "AMD":
        # Ryzen AI 300 and Ryzen AI Max carry XDNA 2. Earlier Ryzen 7040/8040 NPUs (XDNA 1) are not supported
        # by FastFlowLM. The runtime's own `flm validate` gives the final answer after download.
        xdna2 = bool(re.search(r"ryzen ai (\d+ )?(hx |max\+? )?\d{3}|ryzen ai max", cpu_name.lower()))
        return {"vendor": "AMD", "generation": "XDNA 2" if xdna2 else "XDNA 1 or unknown",
                "runtime": "flm" if xdna2 else None,
                "note": None if xdna2 else "This AMD NPU generation isn't supported by FastFlowLM yet."}
    if vendor == "Intel":
        return {"vendor": "Intel", "generation": "Intel NPU", "runtime": None,
                "note": "Intel NPUs need OpenVINO, which this version doesn't install yet."}
    if vendor == "Qualcomm":
        return {"vendor": "Qualcomm", "generation": "Hexagon", "runtime": None,
                "note": "Qualcomm NPUs aren't supported in this version yet."}
    return {"vendor": vendor, "generation": "unknown", "runtime": None, "note": "Unrecognised NPU."}


def parse(raw: dict) -> dict:
    """Turn the PowerShell output into a stable shape (also used by the tests)."""
    cpu = raw.get("cpu") or {}
    gpus = []
    for g in raw.get("gpus") or []:
        vendor = _vendor(f"{g.get('vendor')} {g.get('name')}")
        kind = _gpu_kind(g.get("name") or "", vendor)
        if kind == "none":
            continue
        vb = g.get("vram_bytes")
        gpus.append({"name": g.get("name"), "vendor": vendor, "kind": kind, "driver": g.get("driver"),
                     "vram_gb": round(vb / 2**30, 1) if vb else None})
    npus = []
    for n in raw.get("npus") or []:
        if (n.get("status") or "OK") != "OK":
            continue
        npus.append({"name": n.get("name"), "driver": n.get("driver"), **_npu_support(n, cpu.get("name") or "")})
    ram = raw.get("ram_bytes") or 0
    return {
        "os": raw.get("os") or platform.platform(),
        "arch": raw.get("arch") or platform.machine().lower(),
        "cpu": {"name": cpu.get("name"), "cores": cpu.get("cores"), "threads": cpu.get("threads"),
                "vendor": _vendor(cpu.get("vendor") or cpu.get("name") or "")},
        "ram_gb": round(ram / 2**30, 1),
        "gpus": gpus,
        "npus": npus,
        "battery": raw.get("battery") or {"present": False, "on_battery": False},
        "supported": raw.get("supported", True),
    }


def detect() -> dict:
    if platform.system() != "Windows":
        import shutil
        return parse({"cpu": {"name": platform.processor() or platform.machine(), "cores": os.cpu_count()},
                      "ram_bytes": 0, "supported": False, "os": platform.platform(),
                      "arch": platform.machine().lower()}) | {
            "note": "This version installs on Windows only. macOS and Linux are planned.",
            "has_shell": bool(shutil.which("sh"))}
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS],
                         capture_output=True, text=True, timeout=90).stdout.strip()
    raw = json.loads(out) if out else {}
    # PowerShell turns one-item arrays into objects
    for k in ("gpus", "npus"):
        if isinstance(raw.get(k), dict):
            raw[k] = [raw[k]]
    arch = os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE", "")
    raw["arch"] = {"AMD64": "x64", "ARM64": "arm64"}.get(arch.upper(), arch.lower() or platform.machine().lower())
    return parse(raw)
