"""Board power from NVML: the energy counter if supported, else integrated power samples."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from gpu.power import summarize_samples


@contextmanager
def measure(nvml, handle, device, interval_ms):
    def energy_mj():
        # Pre-Volta GPUs have no energy counter.
        try:
            return nvml.nvmlDeviceGetTotalEnergyConsumption(handle)
        except nvml.NVMLError:
            return 0

    def sample():
        rows = []
        while True:
            utilization = nvml.nvmlDeviceGetUtilizationRates(handle).gpu
            clock = nvml.nvmlDeviceGetClockInfo(handle, nvml.NVML_CLOCK_SM)
            memory = nvml.nvmlDeviceGetMemoryInfo(handle).used / 2**20
            temperature = nvml.nvmlDeviceGetTemperature(handle, nvml.NVML_TEMPERATURE_GPU)
            rows.append((time.perf_counter() - start, nvml.nvmlDeviceGetPowerUsage(handle) / 1000, utilization, clock, memory, temperature))
            if stop.wait(interval_ms / 1000):
                return rows

    result = {}
    stop = threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        initial = energy_mj()
        start = time.perf_counter()
        samples = pool.submit(sample)
        yield result
        stop.set()
        seconds = time.perf_counter() - start
        energy = (energy_mj() - initial) / 1000
    result.update(summarize_samples(samples.result(), seconds, "nvml_power_samples"))
    if energy > 0:
        result.update(method="nvml_energy_counter", energy_j=energy, mean_w=energy / seconds)
