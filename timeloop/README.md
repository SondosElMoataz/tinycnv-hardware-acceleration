# Timeloop dataflow exploration

Pre-RTL model of the TinyCNV spatial accelerator (course Step 2.1). It compares a weight-stationary (WS)
and an output-stationary (OS) dataflow on Conv2 and Conv3, with an unconstrained mapper search on the
same hardware as reference. Results are in [results/timeloop](../results/timeloop/).

## Layout

| Path | Content |
| --- | --- |
| `arch/tinycnv.yaml` | Physical hardware: levels, capacities, word widths, bandwidths, 8x8 array |
| `arch/ert.yaml` | Relative energy table; passing it replaces Accelergy estimation |
| `prob/` | Layer shapes from the course specification (Section 2.1) |
| `constraints/hardware.yaml` | Rules implied by the hardware (data placement, no 4-bit partial sums) |
| `constraints/{ws,os,free}.yaml` | Dataflow definitions; `free` adds none |
| `mapper/mapper.yaml` | Search settings, identical for every dataflow |
| `mappings/` | Best WS and OS mapping per layer, as found by the searches |
| `scripts/` | `run.sh` (map or model one layer), `check_workload.py`, `summarize.py` |

## Hardware model (provisional)

```
MainMemory  4-bit codes, 64-bit transfers          (layer backing store)
└─ GLB      16 KiB BRAM, 4-bit codes, 16 codes/cycle (weights, inputs, finished outputs)
   └─ AccBuf  8 banks x 256 x 18 bit, 8 words/cycle  (partial sums; thresholding on read)
      └─ PE[8x8]: PsumRF 8 x 18 b, WeightRF 16 x 4 b, InputRF 16 x 4 b, 4b x 4b MAC
```

- **Precision.** Weights and hidden activations are 4-bit codes; partial sums are 18-bit. The H01
  worst-case dot-product bounds ([requirements](../docs/requirements.md#batchnorm-folding-reference-h01);
  W4 range [-7, 7], bias-free layers) are 48,195, 15,120, 30,240, 107,520 and 6,720 for Conv1–FC2. The
  largest, FC1, needs 18 signed bits (2^17 = 131,072). GLB and MainMemory cannot hold partial sums, so
  `hardware.yaml` keeps the reduction loops C, R, S below the GLB.
- **WS.** C on array rows and M on columns. Each PE holds one weight while P and Q stream past;
  column sums accumulate in AccBuf.
- **OS.** M on rows and P/Q on columns. Each PE accumulates the full C x R x S reduction in PsumRF;
  there is no spatial reduction.
- **Conv1** has 8-bit inputs, but the model counts them as 4-bit words; its input traffic is understated
  2x. FC layers are modelled as 1x1 convolutions.

## Energy model

`arch/ert.yaml` uses relative units (1 = one 16-bit read from a 0.5 KB RF), derived from the Eyeriss
normalised hierarchy. On-chip storage scales with bits per access and sqrt(capacity). The numbers rank
dataflows on identical hardware; they are not FPGA power, which comes from Vivado with `.saif` activity.

Timeloop v3 limits that `summarize.py` corrects:

- A network has one word width. The mapper sees a 4-bit cost per array hop; the summary recomputes array
  traffic as ingresses x hops x bits, with 18-bit partial sums.
- Spatial-reduction adders cost 0 in v3 (`pat::AdderEnergy`). No adder energy is added: WS and OS both
  perform one add per MAC, and the MAC cost includes it.
- Hop counts come from the v3 legacy mesh multicast model, not a row/column bus.

`summarize.py` also reports how the WS/OS energy ratio changes when each energy class is scaled by
0.25x or 4x, so that conclusions do not rest on one coefficient.

## Results

Full tables (energy breakdown, accesses, tiling, sensitivity): [summary.md](../results/timeloop/summary.md).
Energy is in ERT units per MAC.

| Layer | WS cycles | OS cycles | WS util. | OS util. | WS energy/MAC | OS energy/MAC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Conv1 | 18,432 | 6,912 | 0.38 | 1.00 | 3.88 | 3.36 |
| Conv2 | 18,432 | 18,432 | 1.00 | 1.00 | 1.78 | 1.77 |
| Conv3 | 18,432 | 18,432 | 1.00 | 1.00 | 2.23 | 2.12 |
| FC1 | 4,352 | 8,192 | 0.24 | 0.12 | 54.0 | 53.5 |
| FC2 | 45 | 128 | 0.22 | 0.08 | 60.0 | 59.1 |
| Network | 59,693 | 52,096 | | | 10.0 M total | 9.63 M total |

- **Conv2/Conv3 do not separate the dataflows.** Both reach the ideal 18,432 cycles (MACs / 64).
  Energy differs by 0–5%, and the ranking reverses when one coefficient class is scaled by 0.25x or 4x:
  PE register files x4 favour WS (0.62–0.69), AccBuf x4 favours OS (1.52–1.55). WS pays for 18-bit
  read-modify-writes in AccBuf after every column reduction; OS pays for a PsumRF read and write per MAC.
- **Conv1 separates them.** WS can place only C = 3 on the rows (0.38 utilization); OS uses M x Q.
- **FC layers are limited by weight bandwidth.** At batch 1 each weight is used once, so any dataflow
  needs at least 65,536 / 16 = 4,096 cycles for FC1 with a 16-code/cycle GLB port. The OS definition
  here puts only P/Q on columns, leaving 7/8 of the array idle (8,192 cycles). Placing M on both array
  axes for FC layers would keep outputs stationary and reach the same bandwidth limit as WS.
- **MainMemory dominates Conv3 and FC energy** through compulsory traffic, which is identical for both
  dataflows. It disappears if the RTL keeps weights resident in BRAM.
- **The bounded free search did not converge.** Its best Conv2/Conv3 mappings have lower energy
  (1.66, 1.97) but 0.75/0.63 utilization and worse EDP than WS or OS, whose mappings lie inside the
  same space. Treat it as an energy reference, not an optimum.

**Recommendation: output stationary.** It takes 13% fewer cycles over the whole network and 12% less
on-chip energy, with no inter-PE partial-sum chain. AccBuf only stages finished outputs (one write and
one read each); the mappings still tile up to 2,048 of them there (Conv1). The RTL should also let FC
layers use M on the column axis. Per-layer mappings are in `mappings/<layer>_os.yaml`. They need at most
8 PsumRF entries per PE (Conv1/Conv2) and a 16-code/cycle GLB read port, shared by weights (multicast
along rows) and inputs (multicast along columns). Threshold logic sits on the drain path.

Assumptions to verify against the RTL and trained model:

- 18-bit accumulators. They cover the H01 bounds only if folded BatchNorm stays a threshold comparison
  on the raw sum; an added bias term needs a new bound. The contract specifies 32-bit accumulation and
  32-bit FC2 logits, so the RTL must sign-extend 18-bit sums at the output.
- GLB 16 KiB and 16 codes/cycle; AccBuf 4.5 KiB; PsumRF 8 entries; WeightRF/InputRF 16 entries.
- MainMemory as an off-chip layer store versus on-chip weight residency.
- Zero padding stored as data (the Inputs window includes padding).
- Conv1's 8-bit inputs counted as 4-bit words; Conv1 also needs an 8b x 4b multiply (or two passes).
- Max-pooling, thresholding and flatten are not modelled; only MAC layers are.

## Running

Requires Timeloop v3.0.3. The binaries must be on `PATH` and their shared libraries loadable; Accelergy
is not needed because the ERT is supplied. From this directory:

```bash
export PATH=<timeloop>/build:$PATH LD_LIBRARY_PATH=<timeloop>/build
scripts/run.sh map ws conv2                 # -> ../results/timeloop/search/ws/conv2/
scripts/run.sh model mappings/conv2_ws.yaml conv2 /tmp/conv2_ws   # re-evaluate a fixed mapping
python3 scripts/check_workload.py --runs ../results/timeloop/search
python3 scripts/summarize.py ../results/timeloop/search --output ../results/timeloop
```

The scripts use only the Python standard library. Mapper searches are randomised and multi-threaded, so
a repeated search can return a different best mapping. The reported figures are reproducible by
re-evaluating the retained mappings with `timeloop-model`.
