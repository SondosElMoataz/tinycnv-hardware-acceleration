# Integer weights and golden vectors

Made by `model/export_hw.py` from `../w4a4/best.pt` with the integer-only
model in `model/integer_reference.py`. The images are CIFAR-10 test images
0–15. `manifest.json` has their labels, the integer logits, the scales and
the SHA-256 of every file.

```bash
uv run --locked --extra cpu python -m model.export_hw --data-root data
```

All files have one hexadecimal word per line and can be read with `$readmemh`.

| File | Content |
| --- | --- |
| `<layer>_weights.mem` | Signed 4-bit weight codes (-7..7, two's complement), one per line. OIHW order for conv, OI for fc. |
| `weights.hex` | 32-bit words for the 8×8 PE array, conv1 to fc2. Bits `[4r+3:4r]` of word (g, k) hold weight row `8g+r`, column k of the flattened layer. FC2 is padded with zero rows to 16. |
| `thresholds.hex` | 16 words per channel, conv1 to fc1: 15 signed 32-bit thresholds, then 1 if the BatchNorm slope is negative. `code = count(d * sum >= threshold[k])`, with `d = -1` if the flag is set, else +1. |
| `<i>_pixels.hex` | 3,072 uint8 RGB pixels, CHW order. |
| `<i>_expected.hex` | 28,746 words of `{signed 32-bit sum, 4-bit code}`: conv1 before pooling (offset 0), conv2 (16384), conv3 (24576), fc1 (28672), then the 10 fc2 logits with code 0 (28736). |
| `<i>_outputs.hex` | 7,232 4-bit codes written back to the buffer: pooled conv1 (4,096), pooled conv2 (2,048), pooled conv3 (1,024, the CHW flatten) and fc1 (64). |

Real logits are `logit_scale × integer logits`. Replay on the RTL:

```bash
build/os0/Vtb_tinycnv_top +IMAGES=16 +DIR=artifacts/seed42-v1/hw
```
