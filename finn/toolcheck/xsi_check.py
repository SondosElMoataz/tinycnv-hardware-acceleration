"""Compile a counter with FINN's own XSI functions, load it into Python and clock it."""

import itertools
import sys
from pathlib import Path

from finn import xsi

if not xsi.is_available():
    sys.exit("FINN's XSI extension is not available")
from finn_xsi import adapter

work = Path.cwd() / "xsi"
work.mkdir()
adapter.compile_sim_obj("counter", [str(Path(__file__).with_name("counter.v"))], str(work))
sim = adapter.load_sim_obj(str(work), "xsim.dir/counter/xsimk.so")
reset, count = sim.top.getPort("ap_rst_n"), sim.top.getPort("count")
for _ in range(4):
    sim.cycle({})
reset.set(1).write_back()
values = []
for _ in range(10):
    sim.cycle({})
    values.append(int(count.read().as_hexstr(), 16))
if [b - a for a, b in itertools.pairwise(values)] != [1] * 9:
    sys.exit(f"The counter returned {values}")
print("PASS")
