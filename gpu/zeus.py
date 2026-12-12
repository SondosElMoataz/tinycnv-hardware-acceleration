"""GPU energy over the measurement window, read with Zeus."""

from contextlib import contextmanager
from importlib.metadata import version


@contextmanager
def measure(nvml, handle, device, interval_ms):
    from zeus.monitor import ZeusMonitor  # installed only with --extra gpu

    monitor = ZeusMonitor(gpu_indices=[device.index], cpu_indices=[])
    result = {}
    monitor.begin_window("benchmark")
    yield result
    window = monitor.end_window("benchmark")
    energy = window.gpu_energy[device.index]
    result.update(method="zeus", version=version("zeus-ml"), window_seconds=window.time, energy_j=energy, mean_w=energy / window.time)
