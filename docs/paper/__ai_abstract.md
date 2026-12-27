<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "spawn a new agent that create two md files __ai_abstract_introduction.md one abstract and another introduction that suggest multiple styles and examples guiding through techincal writing best practices". Updated with prompt: "okay update document and """We present an FPGA accelerator for TinyCNV""" did we propse a better pipeline but we didn't present accelerator as acc is the actual hw ?" -->

# Writing the Abstract: "No Layer Left Waiting"

This is a writing guide, not the abstract itself. Pick one style below, adapt it, and check it against the
checklist at the end. Every number comes from the tables in `ieeeconf.tex`.

Further reading (by name): Strunk and White, *The Elements of Style*; Gopen and Swan, "The Science of Scientific
Writing" (American Scientist, 1990); Zobel, *Writing for Computer Science*.

---

## 1. Rules

An abstract answers five questions, in this order. Give each one to three sentences.

| Part | Question it answers | For this paper |
|---|---|---|
| Context | What area, and why does it matter? | Low-bit CNN inference on FPGAs |
| Problem | What goes wrong with current designs? | A shared array runs layers one after another, so most hardware waits; FINN is limited by its Conv1 input window generator |
| Approach | What did we design, and how? | A layer pipeline: each layer has its own hardware; steps explored with Timeloop and analytical models, then built in SystemVerilog |
| Key numbers | How well does it work, compared to what? | 256 cycles/image, 976.6k images/s, 9.34 µJ/image, against a shared array, FINN and a T4 GPU |
| Takeaway | What should the reader remember? | Giving every layer its own hardware pays off in both speed and energy for small quantized CNNs |

Rules of thumb:

- **Length:** IEEE conferences ask for 150 to 250 words, one paragraph, no citations, no figures, no equations.
  Aim for about 180 to 220.
- **Numbers with baselines.** "976.6k images/s" means little alone; "3.4× the throughput of the fastest FINN
  build" tells the reader what it means. Give the absolute number and the comparison.
- **Name the platform and precision.** ZU9EG, 4-bit weights and activations, CIFAR-10, 250 MHz.
- **Say how numbers were obtained.** We did not run the design on a board. Results are post place-and-route,
  power is estimated from simulated activity of the routed design, and accuracy comes from RTL simulation of all
  10,000 test images. Modeled results must be called modeled.
- **"Accelerator" vs "design".** We designed, built in RTL, and placed and routed an accelerator, but never
  measured it on hardware. "We present an FPGA accelerator" is common in FPGA papers but suggests a board
  measurement. Prefer "We design a layer-pipelined accelerator ... and evaluate it after place and route" or
  "We propose a layer pipeline ...". Never write "measured on the board".
- **Define every acronym you use, or don't use it.** DSP, LUT, BRAM are common in FPGA venues; spell out MAC once.
- **Past tense for what we did, present tense for what is true.** "We built ..." / "The design finishes one
  image every 256 cycles."
- **No result that is not in the paper.**
- **Write it last.** Rewrite it after Results and Conclusion are fixed.

---

## 2. Styles

Ratios, computed from the tables:

- Throughput against FINN, 333 MHz: 976.6k / 288.1k = 3.4×.
- Throughput against FINN, 250 MHz: 976.6k / 216.1k = 4.5× (also 1,157 / 256 cycles).
- Throughput against the single shared array: 976.6k / 231.9k = 4.2×.
- Throughput against the T4, FP32 batch 64: 976.6k / 77.9k = 12.5×.
- Energy against FINN: 26.4 / 9.34 = 2.8× less (250 MHz); 25.7 / 9.34 = 2.8× less (333 MHz).
- Energy against the single shared array: 13.8 / 9.34 = 1.5× less.
- Energy against the T4, FP32 batch 64: 670 / 9.34 = 72× less.
- Latency: 2.56 µs, against 6.69 µs for FINN at 333 MHz.
- Accuracy: 81.62% top-1, logits equal to the integer reference on all 10,000 images.

### Style A: Numbers-first

**What it is.** Opens with the main result in the first or second sentence, then explains how it was reached.

**When to use.** When one number is clearly the headline (976.6k images/s) and readers know the area.

**Example (about 200 words).**

> We design a layer-pipelined accelerator for TinyCNV, a CIFAR-10 convolutional neural network with 4-bit weights
> and activations, that classifies 976.6k images per second on the AMD Zynq UltraScale+ ZU9EG at 250 MHz after
> place and route. Every layer has its own hardware, and each layer finishes one image every 256 cycles. Conv1 and
> Conv2 use multiply-accumulate (MAC) units with weights wired into lookup tables (LUTs). Conv3 uses 1,152 DSP48E2
> slices, each computing four 4-bit MACs, chained in cascades of nine. We chose the design steps with Timeloop and
> analytical models before writing SystemVerilog. The routed design uses 153.7k LUTs and draws 9.12 W, estimated
> from simulated activity, which gives 9.34 µJ per image and a latency of 2.56 µs. It reaches 81.62% top-1
> accuracy, equal to the integer reference on all 10,000 test images. Against the fastest FINN build on the same
> device, it has 3.4× the throughput and uses 2.8× less energy per image; against a single shared array, 4.2× the
> throughput and 1.5× less energy. Giving each layer its own hardware improves both speed and energy for small
> quantized networks.

### Style B: Problem-first

**What it is.** Opens with the problem (layers waiting for shared hardware), then the idea that removes it, then
the numbers.

**When to use.** When the title is about the problem ("No Layer Left Waiting" is).

**Example (about 200 words).**

> FPGA accelerators for convolutional neural networks often run all layers on one shared compute array, so while
> one layer runs, the hardware sized for the others waits. Dataflow frameworks such as FINN give each layer its own
> hardware, but their slowest layer still sets the rate. We propose a layer pipeline for TinyCNV, a CIFAR-10
> network with 4-bit weights and activations, on the AMD Zynq UltraScale+ ZU9EG, in which every layer finishes one
> image every 256 cycles. The first two convolutions use multiply-accumulate (MAC) units with weights fixed in
> lookup tables; the third packs four 4-bit MACs into each of 1,152 DSP48E2 slices. We chose each step with
> Timeloop and analytical models, then built the design in SystemVerilog and placed and routed it at 250 MHz. It
> classifies 976.6k images per second at 9.12 W, or 9.34 µJ per image, with 81.62% top-1 accuracy. The fastest
> FINN build needs 1,157 cycles and 25.7 µJ per image, and a single shared array needs 1,078 cycles and 13.8 µJ.
> Our design is 3.4× faster than FINN and uses 2.8× less energy per image.

### Style C: Contribution-list

**What it is.** Short context, then the contributions one by one ("First, ... Second, ... Third, ..."), then one
sentence of results. Still one paragraph.

**When to use.** When the paper has several separate techniques reviewers will look for.

**Example (about 210 words).**

> We describe a layer-pipelined accelerator for TinyCNV, a CIFAR-10 convolutional neural network with 4-bit
> weights and activations, on the AMD Zynq UltraScale+ ZU9EG. The paper makes three contributions. First, we give
> every layer its own hardware and balance the layers so that each finishes one image every 256 cycles. Second, we
> fit each layer to the FPGA resource that suits it: Conv1 and Conv2 use lookup-table (LUT) multiply-accumulate
> (MAC) units with weights wired into logic, and Conv3 packs four 4-bit MACs into each of 1,152 DSP48E2 slices
> with cascades of nine. Third, we choose the design steps with Timeloop and analytical models and compare the
> modeled steps with the built design. After place and route at 250 MHz, the design uses 153.7k LUTs and reaches
> 976.6k images per second at 9.12 W (9.34 µJ per image, estimated from simulated activity), with 81.62% top-1
> accuracy. This is 3.4× the throughput of the fastest FINN build with 2.8× less energy per image, and 4.2× the
> throughput of a single shared array with 1.5× less energy.

### Style D: Comparison-led

**What it is.** Built around the comparison with the baselines, named early with numbers side by side.

**When to use.** At an FPGA venue where FINN is well known and the first question is "is this better than FINN?".

**Example (about 200 words).**

> How much does a quantized CNN gain on an FPGA when every layer gets hardware sized to finish together? We answer
> this for TinyCNV, a CIFAR-10 network with 4-bit weights and activations, on the AMD Zynq UltraScale+ ZU9EG. We
> compare our layer pipeline with a single shared array, two FINN builds and an NVIDIA T4 GPU, all FPGA designs
> after place and route. Our design uses lookup-table multiply-accumulate (MAC) units with fixed weights for Conv1
> and Conv2 and 1,152 DSP48E2 slices with four 4-bit MACs each for Conv3. At 250 MHz it needs 256 cycles per image,
> against 1,078 for the shared array and 1,157 for FINN, and classifies 976.6k images per second, 3.4× the fastest
> FINN build at 333 MHz and 12.5× the T4. At 9.12 W it uses 9.34 µJ per image, against 13.8 µJ for the shared
> array, 25.7 µJ for FINN and 670 µJ for the T4. The cost is area: 153.7k LUTs, against 33.0k for the shared array
> and 60.1k for FINN.

---

## 3. Common mistakes

| Mistake | Bad | Fixed |
|---|---|---|
| Hype instead of numbers | "We propose a revolutionary accelerator with unprecedented throughput." | "The design classifies 976.6k images per second, 3.4× the fastest FINN build on the same device." |
| Number without a baseline | "Our design reaches 9.34 µJ per image." | "Our design uses 9.34 µJ per image, 2.8× less than FINN (25.7 µJ)." |
| Hiding that a result is modeled | "The pipeline reaches 128 cycles per image." | "The model predicts 128 cycles per image; the built design reaches 256 cycles with fewer DSPs." |
| Implying a board measurement | "Measured on the ZU9EG, it draws 9.12 W." | "After place and route, it draws 9.12 W, estimated from simulated activity." |
| Vague subject ("this", "it") | "This allows it to be faster." | "Giving each layer its own hardware lets all layers work at the same time." |
| Acronym soup | "Conv3 uses 4x MAC/DSP with PCIN cascades." | "Conv3 computes four 4-bit multiply-accumulates in each DSP48E2 and adds them in chains of nine DSPs." |
| Mixing tenses | "We build the design and it was 4.2× faster." | "We built the design; it is 4.2× faster than the shared array." |
| Missing takeaway | Ends on a number. | Ends with one sentence on what the numbers mean. |
| Citations or figure refs in the abstract | "As shown in Fig. 1 [12], ..." | Remove; the abstract must stand alone. |

---

## 4. Checklist

- [ ] One paragraph, 150 to 250 words (count with `wc -w`, excluding LaTeX commands).
- [ ] Context, problem, approach, key numbers, takeaway, in that order.
- [ ] Device (ZU9EG), clock (250 MHz), network (TinyCNV), precision (4-bit weights and activations), dataset
      (CIFAR-10) named.
- [ ] Every headline number has a baseline next to it.
- [ ] Every number matches the tables in `ieeeconf.tex` exactly.
- [ ] Modeled results called modeled; built results called post place-and-route; no claim of board measurement.
- [ ] Power method stated (estimated from simulated activity of the routed design).
- [ ] Accuracy stated: 81.62% top-1 on all 10,000 test images.
- [ ] No citations, figures, equations, or undefined acronyms.
- [ ] No hype words (revolutionary, unprecedented, novel paradigm, game-changing, state-of-the-art without proof).
- [ ] Read aloud once: each sentence has one main idea.
