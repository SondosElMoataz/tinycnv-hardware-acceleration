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

Reopening a checkpoint may give slightly different placement and timing than the main flow. Do not mix the two in one comparison. Power is not
included. Less memory is expected from the separate processes and fewer threads, but has not been measured.
