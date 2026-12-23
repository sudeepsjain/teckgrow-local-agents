"""Every file the tool downloads, pinned to an exact version and its published SHA-256.

A download whose checksum doesn't match is deleted and never run. To move to a newer
version, change the entry here and re-run the self-test: a different runtime or model
file can behave differently (see results in the README).
"""
from __future__ import annotations

RUNTIMES = {
    "llamacpp-vulkan-x64": {
        "name": "llama.cpp b13608 (Vulkan, x64)",
        "url": "https://github.com/ggml-org/llama.cpp/releases/download/b13608/llama-b13608-bin-win-vulkan-x64.zip",
        "sha256": "f6d1a28b0e13ce215aee5327478282ca9e0f0c6cfabe5cd299313306924d1d1c",
        "size": 31131969, "exe": "llama-server.exe", "tested": True,
    },
    "llamacpp-vulkan-arm64": {
        "name": "llama.cpp b13608 (Vulkan, Arm64)",
        "url": "https://github.com/ggml-org/llama.cpp/releases/download/b13608/llama-b13608-bin-win-vulkan-arm64.zip",
        "sha256": "5bf13bfe167977531b41bc5d7ccdbc8c69a1898aa435b9e1837745b67d5df287",
        "size": 20261465, "exe": "llama-server.exe", "tested": False,
    },
    "flm": {
        "name": "FastFlowLM 1.0.17 (AMD Ryzen AI NPU)",
        "url": "https://github.com/ROCm/FastFlowLM/releases/download/v1.0.17/fastflowlm_1.0.17_windows_amd64.zip",
        "sha256": "1cfa27b8663189ec5f3e51fef097b007dc8401fed9a3e6db4c1a86eb9b6f7ec5",
        "size": 67482834, "exe": "flm.exe", "tested": True,
    },
}

# Models, by size. `gguf` is used by llama.cpp (GPU or CPU); `flm` is FastFlowLM's tag for the
# same weights converted for the NPU (FastFlowLM downloads and verifies those itself).
MODELS = {
    "qwen3-4b": {
        "name": "Qwen3-4B",
        "min_ram_gb": 12,
        "gguf": {"file": "Qwen3-4B-Q4_K_M.gguf",
                 "url": "https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/main/Qwen3-4B-Q4_K_M.gguf",
                 "sha256": "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5",
                 "size": 2497280256},
        "flm": "qwen3:4b",
        "tested": True,
    },
    "qwen3-1.7b": {
        "name": "Qwen3-1.7B",
        "min_ram_gb": 6,
        "gguf": {"file": "Qwen3-1.7B-Q8_0.gguf",
                 "url": "https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q8_0.gguf",
                 "sha256": "061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a",
                 "size": 1834426016},
        "flm": "qwen3:1.7b",
        "tested": False,
    },
}
