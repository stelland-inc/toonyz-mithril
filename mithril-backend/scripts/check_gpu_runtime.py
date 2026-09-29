"""#877 — prove torch and onnxruntime actually RUN on the GPU, not just see it.

`torch.cuda.is_available()` and `ort.get_available_providers()` both pass on a box where
nothing ever executes on the card: the first only finds the driver, the second only lists
what the wheel was built with. onnxruntime then falls back to CPU at session creation
with a single warning line — `local_embeddings._open_ccip` included — and the identity
evaluator keeps producing verdicts at CPU speed. This script runs real work on each card
and on the real CCIP session, and compares it against CPU so a wrong-but-running kernel
(sm_120 without matching kernels) is caught too.

Run it where the GPU stack is installed — inside a GPU worker container. By path works
everywhere, including containers built before scripts/ was copied into the image:

    docker compose -f docker-compose.yml -f docker-compose.gpu.yml \
        -f docker-compose.gpu.device.yml \
        exec gpu-worker-light-1 python scripts/check_gpu_runtime.py

    python scripts/check_gpu_runtime.py --model /path/to/model_feat.onnx   # any ONNX file

Without `--model` it uses the staged CCIP weights (`LOCAL_FACE_WEIGHTS_DIR`) through the
production loader; if none are staged it builds a tiny model in-process instead. Exits
non-zero if any FAIL fired. Reads nothing from Firestore, writes nothing.
"""

from __future__ import annotations

import argparse
import io
import sys
import tempfile
import time
from pathlib import Path

# Runnable as a plain file too (`python scripts/check_gpu_runtime.py`, or copied into a
# container built before scripts/ was baked in): put the backend root on the path so the
# `app.*` imports for the staged-CCIP checks still resolve.
_BACKEND_ROOT = Path(__file__).resolve().parent.parent
if (_BACKEND_ROOT / "app").is_dir() and str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

FAILED = False


def section(title: str) -> None:
    print(f"\n== {title}")


def ok(msg: str) -> None:
    print(f"  PASS  {msg}")


def warn(msg: str) -> None:
    print(f"  WARN  {msg}")


def fail(msg: str) -> None:
    global FAILED
    FAILED = True
    print(f"  FAIL  {msg}")


def info(msg: str) -> None:
    print(f"        {msg}")


# ------------------------------------------------------------------------- torch


def check_torch() -> None:
    section("1. torch")
    try:
        import torch
    except Exception as e:
        fail(f"import torch failed: {e}")
        return

    info(f"torch {torch.__version__}, built for CUDA {torch.version.cuda}")
    if not torch.cuda.is_available():
        fail("torch.cuda.is_available() is False -- driver or CUDA runtime not visible")
        return

    count = torch.cuda.device_count()
    ok(f"{count} CUDA device(s) visible")
    arch_list = torch.cuda.get_arch_list()
    info(f"compiled arches: {' '.join(arch_list)}")

    torch.manual_seed(0)
    a = torch.randn(1024, 1024)
    b = torch.randn(1024, 1024)
    expected = a @ b

    for i in range(count):
        name = torch.cuda.get_device_name(i)
        major, minor = torch.cuda.get_device_capability(i)
        label = f"cuda:{i} {name} (sm_{major}{minor})"
        if f"sm_{major}{minor}" not in arch_list:
            # No native kernels for this card; torch may still JIT from PTX, so the
            # matmul below is the real verdict — this only explains a failure.
            warn(f"{label}: sm_{major}{minor} not in the compiled arch list")
        try:
            device = torch.device("cuda", i)
            got = (a.to(device) @ b.to(device)).cpu()
            err = (got - expected).abs().max().item()
            # TF32 may be on for fp32 matmul; 1e-1 on 1024-long dot products of N(0,1)
            # values is loose enough for that and far tighter than garbage kernels.
            if err < 1e-1:
                ok(f"{label}: fp32 matmul matches CPU (max err {err:.2e})")
            else:
                fail(f"{label}: fp32 matmul disagrees with CPU (max err {err:.2e}) -- kernels run but compute wrong")

            got_bf16 = (a.to(device, torch.bfloat16) @ b.to(device, torch.bfloat16)).float().cpu()
            rel = ((got_bf16 - expected).norm() / expected.norm()).item()
            if rel < 2e-2:
                ok(f"{label}: bf16 matmul ok (rel err {rel:.2e})")
            else:
                fail(f"{label}: bf16 matmul rel err {rel:.2e}")
            free, total = torch.cuda.mem_get_info(i)
            info(f"memory: {free / 2**30:.1f} GiB free of {total / 2**30:.1f} GiB")
        except Exception as e:
            fail(f"{label}: GPU op raised {type(e).__name__}: {e}")


# ------------------------------------------------------------------ onnxruntime


# Hand-encoded ONNX protobuf. Both obvious routes need the `onnx` package, which the GPU
# image does not install: `onnx.helper` directly, and `torch.onnx.export` even with
# dynamo=False. Field numbers are from onnx.proto; the graph is y = Relu(x @ W).


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        byte = n & 0x7F
        n >>= 7
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _field(num: int, value: int | bytes | str) -> bytes:
    if isinstance(value, int):
        return _varint(num << 3) + _varint(value)
    if isinstance(value, str):
        value = value.encode()
    return _varint(num << 3 | 2) + _varint(len(value)) + value


def _float_value_info(name: str, dims: list[int]) -> bytes:
    shape = b"".join(_field(1, _field(1, d)) for d in dims)  # TensorShapeProto.dim.dim_value
    tensor_type = _field(1, 1) + _field(2, shape)  # elem_type FLOAT, shape
    return _field(1, name) + _field(2, _field(1, tensor_type))  # ValueInfoProto


def _tiny_model(dir_: Path) -> Path | None:
    """Write a small MatMul+Relu ONNX model (x: 64x512, W: 512x512) with no dependencies."""
    import numpy as np

    weights = np.random.default_rng(0).standard_normal((512, 512)).astype("<f4")
    initializer = (
        _field(1, 512) + _field(1, 512)  # dims
        + _field(2, 1)  # data_type FLOAT
        + _field(8, "W") + _field(9, weights.tobytes())  # name, raw_data
    )
    matmul = _field(1, "x") + _field(1, "W") + _field(2, "h") + _field(4, "MatMul")
    relu = _field(1, "h") + _field(2, "y") + _field(4, "Relu")
    graph = (
        _field(1, matmul) + _field(1, relu) + _field(2, "gpu_check")
        + _field(5, initializer)
        + _field(11, _float_value_info("x", [64, 512]))
        + _field(12, _float_value_info("y", [64, 512]))
    )
    model = _field(1, 8) + _field(7, graph) + _field(8, _field(2, 17))  # ir 8, opset 17
    path = dir_ / "tiny.onnx"
    path.write_bytes(model)
    return path


def _staged_ccip() -> Path | None:
    try:
        from app.services.local_embeddings import local_face_weights_path

        path = local_face_weights_path()
    except Exception as e:
        info(f"staged CCIP lookup failed ({type(e).__name__}: {e})")
        return None
    if path is None:
        info("LOCAL_FACE_WEIGHTS_DIR not set -- no staged CCIP")
        return None
    if not path.exists():
        warn(f"LOCAL_FACE_WEIGHTS_DIR points at {path}, which does not exist")
        return None
    return path


def _random_input(session):
    import numpy as np

    inp = session.get_inputs()[0]
    shape = [d if isinstance(d, int) and d > 0 else 1 for d in inp.shape]
    rng = np.random.default_rng(0)
    return inp.name, rng.standard_normal(shape).astype(np.float32)


def _timed_run(session, feed, runs: int = 5) -> tuple[list, float]:
    out = session.run(None, feed)  # warm-up: first CUDA run includes kernel selection
    start = time.perf_counter()
    for _ in range(runs):
        out = session.run(None, feed)
    return out, (time.perf_counter() - start) / runs * 1000


def check_onnxruntime(model_arg: str | None) -> None:
    section("2. onnxruntime")
    try:
        import numpy as np
        import onnxruntime as ort
    except Exception as e:
        fail(f"import onnxruntime failed: {e}")
        return

    info(f"onnxruntime {ort.__version__}, device {ort.get_device()}")

    # Same preload the production loader does: the -runtime base image ships no cuDNN,
    # the torch cu128 wheel brings it as nvidia-* pip packages and this points ort at them.
    if hasattr(ort, "preload_dlls"):
        try:
            ort.preload_dlls()
            ok("ort.preload_dlls() succeeded")
        except Exception as e:
            warn(f"ort.preload_dlls() failed ({e}) -- CUDA provider will likely fall back to CPU")
    else:
        info("ort.preload_dlls() not present in this version")

    available = ort.get_available_providers()
    info(f"available providers: {available}")
    if "CUDAExecutionProvider" not in available:
        fail("CUDAExecutionProvider not in the build -- the CPU-only onnxruntime wheel is installed")
        return

    with tempfile.TemporaryDirectory() as tmp:
        if model_arg:
            model, source = Path(model_arg), "--model"
        else:
            model = _staged_ccip()
            source = "staged CCIP (production loader path)"
            if model is None:
                model, source = _tiny_model(Path(tmp)), "tiny built-in model"
        if model is None:
            return
        info(f"model: {model} [{source}]")

        try:
            gpu = ort.InferenceSession(str(model), providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
        except Exception as e:
            fail(f"CUDA session creation raised {type(e).__name__}: {e}")
            return
        used = gpu.get_providers()
        info(f"session providers: {used}")
        if used[0] != "CUDAExecutionProvider":
            fail("session fell back to CPU -- see the onnxruntime warning above for the missing library (usually libcudnn / libcublasLt)")
            return
        ok("session is on CUDAExecutionProvider")

        cpu = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])
        name, x = _random_input(gpu)
        try:
            gpu_out, gpu_ms = _timed_run(gpu, {name: x})
        except Exception as e:
            fail(f"CUDA inference raised {type(e).__name__}: {e}")
            return
        cpu_out, cpu_ms = _timed_run(cpu, {name: x})

        g = np.asarray(gpu_out[0], dtype=np.float64).ravel()
        c = np.asarray(cpu_out[0], dtype=np.float64).ravel()
        cos = float(g @ c / (np.linalg.norm(g) * np.linalg.norm(c) + 1e-12))
        if not np.all(np.isfinite(g)):
            fail("CUDA output has NaN/Inf")
        elif cos > 0.999:
            ok(f"CUDA output matches CPU (cosine {cos:.6f})")
        else:
            fail(f"CUDA output diverges from CPU (cosine {cos:.6f}) -- kernels run but compute wrong")
        info(f"latency per run: CUDA {gpu_ms:.1f} ms, CPU {cpu_ms:.1f} ms ({cpu_ms / max(gpu_ms, 1e-6):.1f}x)")


def check_production_loader() -> None:
    """Load CCIP exactly as the identity evaluator does and report where it landed."""
    section("3. Production CCIP loader")
    path = _staged_ccip()
    if path is None:
        info("skipped -- no staged CCIP weights")
        return
    try:
        from PIL import Image

        from app.services.local_embeddings import _open_ccip

        backend = _open_ccip(str(path))
        providers = backend._session.get_providers()
        buf = io.BytesIO()
        Image.new("RGB", (256, 256), (200, 150, 120)).save(buf, format="PNG")
        vec = backend.embed(buf.getvalue())
    except Exception as e:
        fail(f"_open_ccip / embed raised {type(e).__name__}: {e}")
        return
    if providers[0] == "CUDAExecutionProvider":
        ok(f"identity evaluator loads CCIP on CUDA, embedding dim {len(vec)}")
    else:
        fail(f"identity evaluator loads CCIP on {providers[0]} -- verdicts run at CPU speed")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", help="ONNX file to test instead of the staged CCIP / tiny model")
    args = ap.parse_args()

    check_torch()
    check_onnxruntime(args.model)
    if not args.model:
        check_production_loader()

    section("Result")
    if FAILED:
        fail("one or more checks failed -- see above")
        return 1
    ok("all checks clear")
    return 0


if __name__ == "__main__":
    sys.exit(main())
