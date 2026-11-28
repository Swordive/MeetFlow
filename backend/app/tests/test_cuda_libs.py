import ctypes
import importlib.util
import pathlib
import tempfile
from types import SimpleNamespace

from app.integrations import cuda_libs


def test_nothing_installed_is_a_quiet_no_op():
    assert cuda_libs.preload_cuda_libs() == []  # no nvidia packages in this environment


def test_libraries_load_in_dependency_order_and_failures_are_skipped():
    folder = pathlib.Path(tempfile.mkdtemp())
    for name in ("libcublas.so.12", "libcublasLt.so.12", "libcudnn.so.9", "libcudnn_ops.so.9", "unrelated.so"):
        (folder / name).write_text("")
    real_find_spec, real_cdll = importlib.util.find_spec, ctypes.CDLL
    calls = []

    def fake_find_spec(name, *a, **k):
        return SimpleNamespace(submodule_search_locations=[str(folder)]) if name.startswith("nvidia.") else real_find_spec(name, *a, **k)

    def fake_cdll(path, mode=0):
        if path.endswith("libcudnn_ops.so.9"):
            raise OSError("cannot load")
        calls.append(pathlib.Path(path).name)

    importlib.util.find_spec, ctypes.CDLL = fake_find_spec, fake_cdll
    try:
        loaded = cuda_libs.preload_cuda_libs()
    finally:
        importlib.util.find_spec, ctypes.CDLL = real_find_spec, real_cdll
    assert calls == ["libcublasLt.so.12", "libcublas.so.12", "libcudnn.so.9"] == loaded
