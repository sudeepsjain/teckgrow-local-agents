"""Choose a processor, runtime and model for this machine.

The rules come from our measurements on an AMD Ryzen AI 9 HX 370 (see the README):

- Agents make many short calls. The GPU answered those fastest (about 0.8 s per tiny
  request against 2.6 s on the NPU), so with a usable GPU we default to it.
- The NPU used about half the extra power of the GPU and read long text fastest. With
  "battery" preferred, or with no usable GPU, a supported NPU is chosen.
- The CPU works everywhere and is the fallback.
- Memory decides the model size: Qwen3-4B needs about 12 GB in total, Qwen3-1.7B about 6 GB.

Whatever is chosen, the self-test on this machine decides whether it's good enough.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .artifacts import MODELS


@dataclass
class Plan:
    processor: str            # gpu | npu | cpu
    runtime: str              # key in artifacts.RUNTIMES
    model: str                # key in artifacts.MODELS
    device_name: str
    why: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    options: list[dict] = field(default_factory=list)   # every processor this machine could use

    def to_dict(self) -> dict:
        return asdict(self)


def _usable_gpu(hw: dict) -> dict | None:
    gpus = [g for g in hw.get("gpus", []) if g["kind"] in ("discrete", "integrated")]
    gpus.sort(key=lambda g: (g["kind"] != "discrete", -(g.get("vram_gb") or 0)))
    return gpus[0] if gpus else None


def _supported_npu(hw: dict) -> dict | None:
    return next((n for n in hw.get("npus", []) if n.get("runtime") == "flm"), None)


def options(hw: dict) -> list[dict]:
    arch = hw.get("arch", "x64")
    llama = "llamacpp-vulkan-arm64" if arch == "arm64" else "llamacpp-vulkan-x64"
    out = []
    gpu = _usable_gpu(hw)
    if gpu:
        out.append({"processor": "gpu", "runtime": llama, "device_name": gpu["name"]})
    npu = _supported_npu(hw)
    if npu and arch == "x64":
        out.append({"processor": "npu", "runtime": "flm", "device_name": npu["name"]})
    out.append({"processor": "cpu", "runtime": llama, "device_name": hw.get("cpu", {}).get("name") or "CPU"})
    return out


def model_for(hw: dict) -> tuple[str, list[str]]:
    ram = hw.get("ram_gb") or 0
    if ram >= MODELS["qwen3-4b"]["min_ram_gb"]:
        return "qwen3-4b", [f"{ram:g} GB of memory fits Qwen3-4B, the model we tested most."]
    if ram >= MODELS["qwen3-1.7b"]["min_ram_gb"]:
        return "qwen3-1.7b", [f"{ram:g} GB of memory is too little for Qwen3-4B alongside your other programs, "
                              "so we use the smaller Qwen3-1.7B."]
    return "qwen3-1.7b", []


def recommend(hw: dict, prefer: str = "speed", processor: str | None = None, model: str | None = None) -> Plan:
    """prefer: 'speed' (default) or 'battery'. processor/model force a choice (the user's override)."""
    opts = options(hw)
    by = {o["processor"]: o for o in opts}
    why, warnings = [], []

    if not hw.get("supported", True):
        warnings.append(hw.get("note") or "This system isn't supported yet.")

    if processor and processor in by:
        pick = by[processor]
        why.append(f"You chose the {processor.upper()}.")
    elif prefer == "battery" and "npu" in by:
        pick = by["npu"]
        why.append("You asked to save battery. The NPU used about half the extra power of the GPU in our tests, "
                   "at about 70% of the speed.")
    elif "gpu" in by:
        pick = by["gpu"]
        why.append("Agents make many short requests, and the GPU answered those fastest in our tests.")
        if "npu" in by:
            why.append("Your NPU is supported too: pick it, or recommend for battery, to use about half the power.")
    elif "npu" in by:
        pick = by["npu"]
        why.append("No usable graphics processor was found, and your NPU is supported. It reads long text fastest, "
                   "but each request carries about 2.5 seconds of fixed overhead.")
    else:
        pick = by["cpu"]
        why.append("No usable graphics processor or supported NPU was found, so the model runs on the CPU. "
                   "It works, but expect answers to take a few seconds longer.")

    for n in hw.get("npus", []):
        if n.get("note"):
            warnings.append(f"{n['name']}: {n['note']}")

    if model and model in MODELS:
        mkey = model
        why.append(f"You chose {MODELS[model]['name']}.")
    else:
        mkey, reasons = model_for(hw)
        why += reasons
        ram = hw.get("ram_gb") or 0
        if ram and ram < MODELS["qwen3-1.7b"]["min_ram_gb"]:
            warnings.append(f"Only {ram:g} GB of memory. Even the smallest model may be slow or fail; "
                            "close other programs first.")
    if not MODELS[mkey]["tested"]:
        warnings.append(f"{MODELS[mkey]['name']} hasn't been through our full tests yet. The self-test will "
                        "show whether it's good enough on this machine.")
    if pick["runtime"].endswith("arm64"):
        warnings.append("The Arm64 build of llama.cpp hasn't been tested by us yet.")
    return Plan(processor=pick["processor"], runtime=pick["runtime"], model=mkey,
                device_name=pick["device_name"], why=why, warnings=warnings, options=opts)
