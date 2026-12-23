"""tools/host_cpu.py: compiler flags for Linux and macOS (Intel and Apple Silicon) without running on them."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plain_tests  # noqa: E402
import host_cpu  # noqa: E402


def test_linux_cpuinfo():
    assert host_cpu.linux_has_wide("flags : fpu sse2 avx2 bmi1 bmi2 abm popcnt ")
    assert not host_cpu.linux_has_wide("flags : fpu sse2 avx popcnt ")


def test_intel_mac_sysctl():
    good = {"machdep.cpu.leaf7_features": "RDWRFSGS TSC_THREAD_OFFSET SGX BMI1 AVX2 SMEP BMI2 ERMS INVPCID",
            "machdep.cpu.features": "FPU VME SSE SSE2 SSE3 POPCNT AES AVX1.0", "machdep.cpu.extfeatures": "SYSCALL XD 1GBPAGE EM64T LAHF LZCNT RDTSCP"}
    assert host_cpu.mac_has_wide(good)
    assert not host_cpu.mac_has_wide(dict(good, **{"machdep.cpu.leaf7_features": "SMEP ERMS"}))  # an older Intel Mac (no AVX2)


def test_apple_silicon_gets_portable_flags():
    assert host_cpu.flags("darwin", "arm64") == "-ffp-contract=off"
    assert host_cpu.flags("linux", "aarch64") == "-ffp-contract=off"


Functions = plain_tests.case(globals())
