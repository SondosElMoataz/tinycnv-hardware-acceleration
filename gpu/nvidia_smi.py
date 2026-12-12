"""Sample board power with the nvidia-smi command-line tool."""

import csv
import subprocess
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime

from gpu.power import summarize_samples


@contextmanager
def measure(nvml, handle, device, interval_ms):
    query = "--query-gpu=timestamp,power.draw,utilization.gpu,clocks.sm,memory.used,temperature.gpu"
    command = ["nvidia-smi", "-i", nvml.nvmlDeviceGetUUID(handle), query, "--format=csv,noheader,nounits", "-lms", str(interval_ms)]
    result = {}
    with tempfile.TemporaryFile(mode="w+") as log:
        process = subprocess.Popen(command, stdout=log)
        start = time.time()
        yield result
        seconds = time.time() - start
        process.terminate()
        process.wait()
        log.seek(0)
        rows = []
        for timestamp, watts, util, clock, used, temperature in csv.reader(log):
            t = datetime.strptime(timestamp, "%Y/%m/%d %H:%M:%S.%f").timestamp() - start
            if 0 <= t <= seconds:
                rows.append((t, float(watts), float(util), float(clock), float(used), float(temperature)))
    result.update(summarize_samples(rows, seconds, "nvidia_smi_trapezoid"))
