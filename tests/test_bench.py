"""./restreet bench: the figures of a run from the frame log (tools/restreet_bench.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plain_tests  # noqa: E402
import restreet_bench  # noqa: E402


def test_frame_stats():
    ms = [16.67] * 98 + [50.0, 100.0]
    st = restreet_bench.frame_stats(ms)
    assert st["frames"] == 100 and st["max_ms"] == 100.0 and st["min_fps"] == 10.0
    assert st["over_33ms"] == 2 and st["median_ms"] == 16.67
    assert st["low1_fps"] == 10.0  # the slowest 1 % is the 100 ms frame
    assert 56 < st["mean_fps"] < 56.1  # 100 frames in 1783.7 ms


def test_read_frame_log(tmp_path):
    log = tmp_path / "frames.log"
    log.write_text("frame wall_ms cpu_ms\n8599 40 1\n8600 16.5 1\n8601 17.0 1\n")
    assert restreet_bench.read_frame_log(log, 8600) == [16.5, 17.0]


def test_table_has_a_row_per_renderer():
    t = restreet_bench.table({"classic": restreet_bench.frame_stats([20.0] * 10), "gpu": {"error": "no frames"}})
    assert "classic" in t and "gpu" in t and "mean fps" in t


def test_gpu_clock_files(tmp_path):
    f = tmp_path / "sys/class/drm/card0/device/tile0/gt0/freq0/act_freq"
    f.parent.mkdir(parents=True)
    f.write_text("1150\n")
    (tmp_path / "sys/class/drm/card0/device/tile0/gt1/freq0").mkdir(parents=True)
    (tmp_path / "sys/class/drm/card0/device/tile0/gt1/freq0/act_freq").write_text("400\n")
    assert restreet_bench.gpu_clock_file(tmp_path) == f  # the render tile (gt0)
    assert restreet_bench.gpu_clock_file(tmp_path / "none") is None
    i915 = tmp_path / "i915/sys/class/drm/card1/gt_act_freq_mhz"
    i915.parent.mkdir(parents=True)
    i915.write_text("900\n")
    assert restreet_bench.gpu_clock_file(tmp_path / "i915") == i915


def test_clock_summary():
    s = restreet_bench.clock_summary([0, 0, 1100, 1200, 1800, 1150, 0])  # 0: the GPU idle between frames (not counted)
    assert s == {"gpu_mhz_median": 1175, "gpu_mhz_p10": 1100, "gpu_busy_samples": 4}
    assert restreet_bench.clock_summary([0, 0]) == {}


def test_table_shows_the_clock():
    st = restreet_bench.frame_stats([16.7] * 10)
    st.update({"gpu_mhz_median": 1160})
    assert "GPU MHz" in restreet_bench.table({"gpu": st}) and "1160" in restreet_bench.table({"gpu": st})


def test_compare_with_the_last_run(tmp_path):
    bench = tmp_path / "bench"
    bench.mkdir()
    (bench / "20261205-065706.json").write_text('{"scale": 3, "results": {"gpu": {"mean_fps": 52.9, "low1_fps": 23.4, "gpu_mhz_median": 1250}}}')
    (bench / "20261205-060000.json").write_text('{"scale": 2, "results": {"gpu": {"mean_fps": 60.0}}}')
    last = restreet_bench.previous_run(bench, 3)
    assert last["results"]["gpu"]["mean_fps"] == 52.9
    assert restreet_bench.previous_run(bench, 4) is None
    now = {"gpu": {"mean_fps": 59.1, "low1_fps": 30.0, "gpu_mhz_median": 1800}, "classic": {"mean_fps": 47.0}}
    lines = restreet_bench.compare(now, last)
    assert lines == ["gpu: mean fps 52.9 -> 59.1 (+6.2), 1% low 23.4 -> 30.0 (+6.6), GPU MHz 1250 -> 1800 (+550)"]


def test_present_intervals(tmp_path):
    p = tmp_path / "present.log"
    assert not restreet_bench.present_stats(p, 8601)
    p.write_text("frame interval_ms\n8600 52.3\n8601 16.66\n8602 27.1\n")
    stats = restreet_bench.present_stats(p, 8601)
    assert stats["present"]["frames"] == 2
    assert stats["present"]["p99_ms"] == 27.1
    table = restreet_bench.table({"gpu": stats, "classic": {}})
    assert "present p99 ms" in table and "27.1" in table


def test_separate_texture_benchmarks(tmp_path):
    (tmp_path / "1.json").write_text('{"scale": 3, "textures": false}')
    (tmp_path / "2.json").write_text('{"scale": 3, "textures": true}')
    assert restreet_bench.previous_run(tmp_path, 3)["textures"] is False
    assert restreet_bench.previous_run(tmp_path, 3, True)["textures"] is True


Functions = plain_tests.case(globals())
