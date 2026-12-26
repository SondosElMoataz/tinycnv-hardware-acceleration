# Low-memory Vivado run (optional)

Implements the unchanged [`rtl_v2/`](../../rtl_v2/README.md) design on machines with little RAM. The main flow is `rtl_v2/run.py`; nothing
there depends on this folder.

| | Main flow | This flow |
| --- | --- | --- |
| Vivado commands, options, constraints | `rtl_v2/vivado/implement.tcl` | The same, timing-driven |
| Processes | One for all steps | One each for synthesis, optimization, placement, routing |
| Threads | Vivado's default | 2 (`--threads`) |
| Checkpoints | After routing | After every stage; a repeated command continues there |
| Output | Log file | Terminal and log file, with memory use every minute |

```bash
python3 optional/rtl_v2_lowmem/lowmem.py check    # starts nothing
python3 optional/rtl_v2_lowmem/lowmem.py size     # synthesis only
python3 optional/rtl_v2_lowmem/lowmem.py synth    # continues from size through routing
python3 optional/rtl_v2_lowmem/lowmem.py package  # dist/rtl_v2_lowmem.tar.gz
```

- `build/rtl_v2_lowmem/<period>ns/` holds logs, checkpoints and `memory.csv`. A stage is stopped when RAM and swap together fall below 0.5 GiB.
- `results/rtl_v2_lowmem/<period>ns_size/` is a **resource estimate only**: not placed or routed, and its timing is not a result.
- `results/rtl_v2_lowmem/<period>ns/` is post-route. It counts only if `timing_met` is true in `results.json`.
- Results omit the host name, command lines, local paths and memory records.

Measured with Vivado 2026.2 on four cores and 15 GiB of RAM at 4 ns: synthesis 15 minutes with a peak of 10.5 GiB; optimization to routing 45 minutes,
of which routing 15 minutes with 5.2 GiB. The main flow was not run for comparison. Reopening a checkpoint may give slightly different placement and timing.

## Power and final results

`rtl_v2/run.py power` works on the routed checkpoint, whichever flow made it. From the repository root:

```bash
mkdir -p build/rtl_v2/4ns results/rtl_v2/4ns
cp build/rtl_v2_lowmem/4ns/post_route.dcp build/rtl_v2/4ns/
cp build/rtl_v2_lowmem/4ns/reports_full/facts.txt results/rtl_v2_lowmem/4ns/*.rpt results/rtl_v2/4ns/
python3 rtl_v2/run.py power && python3 rtl_v2/run.py report    # results/rtl_v2/4ns/results.json
```

The archive of `lowmem.py package` holds no test images, so run this in a clone or in the archive of `rtl_v2/run.py package`. The step took about 80 minutes.
