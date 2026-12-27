<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "read document of project CMP627_DNN_Hardware_Acceleration_Project.pdf and write TODO.md with small active bullet points on deliverables ... mark [x] done, [-] doing, [ ] not yet" -->
# TODO

## Model
- [x] Train W4A4 TinyCNV with Brevitas (81.6 %)
- [x] Fold BatchNorm into thresholds
- [x] Export PyTorch weights, .hex/.mem, golden vectors, QONNX

## Phase 1: workload and GPU
- [x] Workload analysis: params, MACs, bytes, ops/byte
- [x] Roofline (FP32, W4A4)
- [x] GPU benchmark, batch 1 and 64 (accuracy, latency, FPS, power)
- [x] Amdahl speedup ceiling
- [x] First-milestone report

## Phase 2: Timeloop and RTL
- [x] Timeloop: compare WS vs OS on Conv2/Conv3
- [x] Timeloop experiments 00–10
- [x] Baseline RTL: PE array, BRAM buffer, FSM, all layers
- [x] Bit-accurate testbench on every layer
- [x] Track C: DSP48E2 packing (RTL V2, experiment 11)
- [x] Ablation: packing on vs off, on one block of four PEs (experiment 11; code at `f9104b3` on `rtl-v2-accelerator`)
- [x] Track A: zero-gating in baseline RTL, ablated on/off with SAIF power
- [x] RTL V2 memory interface: AXI DMA, data-movement study, routed, SAIF power (experiment 11; code at `dca2e67` on `rtl-v2-accelerator`)
- [x] Layer-pipeline RTL (experiment 12), simulation passes
- [x] Experiment 12 built (Conv2→Conv3 register rerun dropped)

## Phase 3: FINN
- [x] FINN flow scripts and folding configs
- [x] Run the FINN builds (e12_max, v2_resources, v2_throughput_optimized)
- [x] Tune PE/SIMD to match the RTL
- [x] Folding that matches experiment 12: not possible, FINN floors at 1,158 cycles (Conv1 input generator)
- [x] FINN rtlsim on CIFAR-10 samples
- [x] Fix zero Conv1 weights in the FINN netlist (memstream patch)
- [x] FINN place and route on ZU9EG

## Phase 4: evaluation
- [x] RTL V2 place and route + SAIF power
- [x] Experiment 12 SAIF power (9.118 W, 614 GOPS/W)
- [x] RTL accuracy on the full 10,000 test images (experiment 12: 81.62 %, logits equal the reference)
- [x] FINN SAIF power (e12_max: 5.71 W, 26.4 µJ/img)
- [x] Fill the 3-way table (GPU / RTL / FINN)
- [-] Supporting plots for the 3-way results table (spec asks for "supporting analysis and plots")

## Final deliverables
- [-] IEEE paper, 6–8 pages (3 pages, text sections empty)
  - [ ] Ablation section: zero-gating on/off, packing on/off
- [ ] Clean, reproducible Git repo (commit FINN patch and Sondos's results)
- [ ] Defense / demo
