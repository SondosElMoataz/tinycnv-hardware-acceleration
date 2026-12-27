<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "try to pipeine, dsp packing ... try to benfit from w4a4 foreach conv except conv1 ... wait for expr03 to finish and 04 then 05 then 06 with best seads from each" -->
# 05: Several 4-bit MACs per DSP (W4A4 packing)

**Question:** the ZU9EG has 2,520 DSP blocks. A DSP48E2 multiplies 27 x 18 bits, far more than one 4 x 4-bit
product. If each DSP does 2 or 4 of our 4-bit MACs at once, how fast does experiment 04's pipeline get on the
same 2,520 DSPs?

## The idea in plain words

- A DSP's multiplier is wide. Put two (or four) 4-bit weights side by side in one input, multiply by one 4-bit
  activation, and the product holds two (or four) separate results in different bit ranges (AMD WP521 for
  INT4; Sommer et al., FPL 2022, show 4 exact 4-bit products per DSP; see `docs/refs/`).
- So one PE = one DSP can do `pack` MACs per cycle. The packed MACs **share the activation** and use
  **different weights**, i.e. they compute different output channels (M) from the same input pixel.
- This is where W4A4 pays off. **Conv1 is not packed**: its input is 8-bit RGB. It keeps experiment 04's
  arrays (`conv1b` already does both 4-bit halves of the input at once).

## How it is modelled in Timeloop

- A PE is now `InputRF -> Lane[0..pack-1] -> (PsumRF, WeightRF, MAC)`: one input register shared by the
  lanes, and per lane its own weight, partial sum and MAC (`make_arch.py`).
- `timeloop/pack_2.yaml`, `pack_4.yaml`: the lanes take output channels M (2 or 4).
- Every experiment 04 stage array is searched again with the **same number of MACs on `pack` times fewer
  PEs (DSPs)**. Example: Conv2's 48x32 RS array (1,536 DSPs) becomes 48x16 with 2 lanes (768 DSPs) or 48x8
  with 4 lanes (384 DSPs).
- 22 Timeloop searches (Conv2, Conv3, FC1 x pack 2, 4).
- `pipeline.py` merges these with experiment 04's results and picks one array per stage for 1,260 and 2,520
  DSPs, without packing, with up to 2, and with up to 4 MACs per DSP.

Run:

```
python experiments/05-dsp-packing/make_arch.py experiments/05-dsp-packing/config.yaml
uv run --locked --extra cpu python experiments/run_timeloop_expr.py experiments/05-dsp-packing/config.yaml
uv run --locked --extra cpu python experiments/05-dsp-packing/pipeline.py experiments/05-dsp-packing/config.yaml
```

## Limits of the model

- Timeloop does not know about DSPs: a packed PE is just `pack` MACs that share an input. The packing tricks
  (guard bits, correction of the sign bits) are assumed to work at full rate, as in the papers.
- Conv1's PEs are counted as one DSP each.
- The LUTs for the extra adders and the correction logic are not counted.

## Results

All 22 searches found a mapping. Charts and tables: `results/pipeline.png`, `results/pipeline.csv`.

### Per stage: packing keeps the cycles and cuts the DSPs

| Layer | Same MACs as exp04 array | DSPs: pack 1 / 2 / 4 | Cycles (all packs) |
|---|---|---|---|
| Conv2 | 48x32 | 1,536 / 768 / 384 | 768 |
| Conv2 | 48x64 | 3,072 / 1,536 / 768 | 384 |
| Conv3 | 48x32 | 1,536 / 768 / 384 | 768 |
| Conv3 | 48x64 | 3,072 / 1,536 / 768 | 384 |
| FC1 | 32x32 | 1,024 / 512 / 256 | 65 |

- Every packed array is 100% busy, with the same cycles as the unpacked array with the same number of MACs.
  Sharing one input value between 2 or 4 lanes costs no speed.
- **Exception: the biggest Conv3 array (96x64 worth of MACs) is only 60% busy** (318 cycles instead of 192). Its
  OnChip read port is busy every cycle: 16 BRAM banks are too few for 6,144 MACs. This is the first place where
  BRAM bandwidth limits a convolution.
- **Energy goes down a little with packing** (Conv2 on 48x32 worth of MACs: 1.77, 1.70, 1.63 million units for
  pack 1, 2, 4), because the lanes share one input register read.

### pipeline.png: the best pipeline for each DSP budget

| DSPs | Up to | Conv1 / Conv2 / Conv3 / FC | Slowest stage | DSPs used | Images per second |
|---|---|---|---|---|---|
| 2,520 | 1 MAC per DSP | 16x32 / 24x32 / 24x32 / 16x16 | 1,728 | 2,304 | 57,900 |
| 2,520 | 2 | 32x32 / 24x16 p2 / 24x16 p2 / 16x8 p2 | 1,536 | 1,920 | 65,100 |
| 2,520 | 4 | **32x32 / 48x8 p4 / 48x8 p4 / 16x4 p4** | **864** | 1,856 | **115,700** |
| 1,260 | 4 | 16x32 / 24x8 p4 / 24x8 p4 / 16x4 p4 | 1,728 | 960 | 57,900 |

(`p4` = 4 MACs per PE; Conv1 is never packed.)

- **Packing 4 MACs per DSP doubles the throughput on the ZU9EG's 2,520 DSPs: 115,700 images per second**
  (experiment 04 without packing: 57,900).
- **Half the chip does what the whole chip did before:** with 4-way packing, 960 DSPs give the same 57,900.
- **Conv1 is now the bottleneck.** It is not packed (8-bit input), so its 32x32 array (1,024 DSPs) takes 864
  cycles, while Conv2 and Conv3 need only 384 DSPs each for 768. The next Conv1 size (32x64, 2,048 DSPs)
  does not fit next to the others, so 664 DSPs stay unused.
- **Packing 2 helps little** (65,100): Conv1 can grow to 32x32, but the other stages cannot double inside the
  budget.

## What we learn

1. **W4A4 pays off through packing:** 4 MACs per DSP give 4x the MACs for the same DSPs, at full speed in the model,
   with slightly less energy.
2. **Conv1 (8-bit input) is the new limit.** Options for later: pack two 4-bit weights against one 8-bit input
   (2 MACs per DSP), build Conv1's MACs from LUTs, or give Conv1 more of the unused DSPs with a finer array
   size (e.g. 32x48).
3. **BRAM bandwidth starts to matter at about 6,000 MACs per stage** (Conv3 at 96x64 worth): such a stage needs
   more than 16 banks.

## config2: packing Conv1 too

Prompt: "current status also continue on expirements". `conv1b` already splits each 8-bit input into two 4-bit
halves on separate PE rows, so each of its PEs also multiplies 4 bits by 4 bits. The same 2 or 4 lanes per DSP
therefore work for Conv1 (lanes take output channels M and share the input half). 6 searches, same results.csv.

| Conv1 array | DSPs | MACs | Cycles |
|---|---|---|---|
| 32x32 (exp04, pack 1) | 1,024 | 1,024 | 864 |
| 8x32 pack 4 | 256 | 1,024 | 864 |
| 8x64 pack 4 | 512 | 2,048 | 432 |
| 8x128 pack 4 | 1,024 | 4,096 | 218 (99% busy: 16 BRAM banks are just enough) |

New best pipelines (`results/pipeline.csv`):

| DSPs | Conv1 / Conv2 / Conv3 / FC | Slowest stage | DSPs used | Images per second | Latency |
|---|---|---|---|---|---|
| 1,260 | 8x32 p4 / 48x8 p4 / 48x8 p4 / 16x4 p4 | 864 | 1,088 | 115,700 | 2,660 |
| **2,520** | **8x64 p4 / 48x16 p4 / 48x16 p4 / 16x4 p4** | **432** | 2,112 | **231,500** | 1,460 |

- **Packing Conv1 doubles the throughput again: 231,500 images per second on 2,520 DSPs** (115,700 without).
- Conv1 is no longer alone at the top: Conv1 432, Conv2 and Conv3 384 cycles. The stages are now nearly
  balanced, so the next gain needs finer array sizes or several arrays per stage (experiment 07).

Seeds passed to experiment 06 (before config2): the 2,520-DSP, pack-4 design (Conv1 32x32, Conv2 48x8 p4, Conv3 48x8 p4,
FC 16x4 p4).

## Measured afterwards

The LUTs that this model leaves out were measured on a routed block of four PEs with 144 multipliers: 36 DSPs and 824 LUTs with four products per DSP, 144 DSPs and 768 LUTs with one.
See the [packing ablation](../11-rtl-v2/README.md#dsp-packing-ablation) of experiment 11.
