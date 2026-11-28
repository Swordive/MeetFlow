"""Make the pip-installed NVIDIA libraries visible to CTranslate2 (stdlib only).

faster-whisper runs on CTranslate2, which loads cuBLAS and cuDNN by name when it first uses the GPU. The pip packages
(nvidia-cublas-cu12, nvidia-cudnn-cu12) put them in site-packages, where the loader does not look, so they are loaded
here by path first. Best effort: a failure only means CTranslate2 will report the missing library itself.
"""
import ctypes
import glob
import importlib.util
import logging
import os

log = logging.getLogger(__name__)

# (package holding the .so files, file patterns, in load order: Lt before cuBLAS, cuDNN's main library before its parts)
_LIBS = [
    ("nvidia.cublas.lib", ["libcublasLt.so.12*", "libcublas.so.12*"]),
    ("nvidia.cudnn.lib", ["libcudnn.so.9*", "libcudnn_*.so.9*"]),
]


def preload_cuda_libs() -> list[str]:
    """Load whatever is found; return the file names that loaded."""
    loaded: list[str] = []
    for package, patterns in _LIBS:
        try:
            spec = importlib.util.find_spec(package)
        except (ImportError, ValueError):
            spec = None
        if spec is None or not spec.submodule_search_locations:
            continue
        folder = list(spec.submodule_search_locations)[0]
        for pattern in patterns:
            for path in sorted(glob.glob(os.path.join(folder, pattern))):
                try:
                    ctypes.CDLL(path, mode=ctypes.RTLD_GLOBAL)
                    loaded.append(os.path.basename(path))
                except OSError:
                    log.debug("could not preload %s", path)
    return loaded
