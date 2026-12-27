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
- [ ] Ablation: packing on vs off
- [x] Track A: zero-gating in baseline RTL, ablated on/off with SAIF power
- [x] Layer-pipeline RTL (experiment 12), simulation passes
- [-] Experiment 12 Vivado rerun with the Conv2→Conv3 register

## Phase 3: FINN
- [x] FINN flow scripts and folding configs
- [ ] Run the FINN build
- [-] Tune PE/SIMD to match the RTL (folding JSONs + estimates done, not built)
- [ ] Folding that matches experiment 12 (256-cycle interval)
- [-] FINN rtlsim on CIFAR-10 samples
- [-] FINN place and route on ZU9EG (e12_max running)

## Phase 4: evaluation
- [x] RTL V2 place and route + SAIF power
- [x] Experiment 12 SAIF power (9.118 W, 614 GOPS/W)
- [ ] RTL accuracy on the full 10,000 test images
- [-] FINN SAIF power
- [ ] Fill the 3-way table (GPU / RTL / FINN)
- [ ] Plots for the paper

## Final deliverables
- [ ] IEEE paper, 6–8 pages
- [ ] Clean, reproducible Git repo (commit experiments 10 and 12)
- [ ] Defense / demo
