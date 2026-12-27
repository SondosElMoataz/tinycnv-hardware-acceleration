AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "after it finishes run FINN on expr-12"
FINN folding for the comparison with experiment 12 (layer pipeline, 256 cycles per image at 4 ns).
FINN's sliding window unit gives at most one window per cycle, so Conv1 (1,024 positions) bounds every FINN build to
>= 1,024 cycles per image. The estimate shows the input side binds first: Conv1's padding and input generator read
the padded 34 x 34 image one pixel (3 channels = SIMD 3, the most) per cycle, 1,156-1,158 cycles. This folding is v2_throughput with Conv3 sped up from 1,152 to 1,024 cycles, so every
layer is at <= 1,024 cycles: FINN's fastest point. MVAUs stay FINN's RTL (DSP) units, as in v2_throughput; an HLS
LUT MVAU of Conv2's size (1,152 multipliers) is slow to build and was not tried.
  Conv1 PE16 SIMD27: 1024 x 16/16 x 27/27 = 1,024           Conv2 PE8 SIMD144: 256 x 32/8 x 144/144 = 1,024
  Conv3 PE4 SIMD288 (full window): 64 x 64/4 = 1,024        FC1 PE4 SIMD16: 64/4 x 1024/16 = 1,024     FC2: 640
