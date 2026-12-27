<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "spawn a new agent that create two md files __ai_abstract_introduction.md one abstract and another introduction that suggest multiple styles and examples guiding through techincal writing best practices" -->

# Writing the Abstract: "No Layer Left Waiting"

This is a writing guide, not the abstract itself. Pick one style below, adapt it, and check it against the
checklist at the end. Every number in the examples comes from `ieeeconf.tex` (Table "Built designs") and
`figures/*.tex`. `[TBD]` marks a number we do not have yet.

Further reading (by name): Strunk and White, *The Elements of Style*; Gopen and Swan, "The Science of Scientific
Writing" (American Scientist, 1990); Zobel, *Writing for Computer Science*.

---

## 1. Rules

An abstract answers five questions, in this order. Give each one to three sentences.

| Part | Question it answers | For this paper |
|---|---|---|
| Context | What area, and why does it matter? | Low-bit CNN inference on FPGAs |
| Problem | What goes wrong with current designs? | A shared array runs layers one after another, so most hardware waits |
| Approach | What did we build, and how? | A layer pipeline: each layer has its own hardware; explored with Timeloop and analytical models first |
| Key numbers | How well does it work, compared to what? | 256 cycles/image, 976.6k images/s, 9.34 uJ/image, against a shared array and FINN |
| Takeaway | What should the reader remember? | Giving every layer its own hardware pays off in both speed and energy for small quantized CNNs |

Rules of thumb:

- **Length:** IEEE conferences ask for 150 to 250 words, one paragraph, no citations, no figures, no equations.
  Aim for about 180 to 220.
- **Numbers with baselines.** "976.6k images/s" means little alone; "4.2x the throughput of a single shared array"
  tells the reader what it means. Give the absolute number and the comparison.
- **Name the platform and precision.** Readers search by device and bit width: ZU9EG, 4-bit weights and
  activations, CIFAR-10, 250 MHz.
- **Say how numbers were obtained.** "Post-route" and "power from simulated activity of the routed netlist" tell
  the reader how much to trust the numbers. Modeled results must be called modeled.
- **Define every acronym you use, or don't use it.** DSP, LUT, BRAM are common in FPGA venues; spell out MAC once.
- **Past tense for what we did, present tense for what is true.** "We built ..." / "The pipeline finishes one
  image every 256 cycles."
- **No result that is not in the paper.** If FINN power is not measured, the abstract cannot compare energy
  against FINN.
- **Write it last.** Draft a placeholder early, but rewrite it after Results and Conclusion are fixed.

---

## 2. Styles

Useful ratios, computed from the tables (check them again before submitting):

- Throughput against shared array: 976.6k / 231.9k = 4.2x (also 1,078 / 256 cycles = 4.2x).
- Cycles against FINN, fastest folding: 1,157 / 256 = 4.5x.
- Cycles against the generic 8x8 array: 80,974 / 256 = 316x.
- Energy against shared array: 9.34 / 13.8 = 0.68, i.e. 32% less energy per image.

### Style A: Numbers-first

**What it is.** Opens with the main result in the first or second sentence, then explains how it was reached.

**When to use.** When one number is clearly the headline (here: 976.6k images/s, or 256 cycles per image), and the
venue's readers know the area well enough not to need much context.

**Example (about 190 words).**

> We present an FPGA accelerator for TinyCNV, a CIFAR-10 convolutional neural network with 4-bit weights and
> activations, that classifies 976.6k images per second on the AMD Zynq UltraScale+ ZU9EG at 250 MHz. The design is
> a layer pipeline: every layer has its own hardware, and each layer finishes one image every 256 cycles. Conv1 and
> Conv2 use multiply-accumulate (MAC) units with weights wired into lookup tables (LUTs). Conv3 uses 1,152 DSP48E2
> slices, each computing four 4-bit MACs, chained in cascades of nine. FC1 uses LUT MACs with weights in block RAM.
> We explored the design steps with Timeloop and analytical models before writing SystemVerilog. After place and
> route, the design uses 153.7k LUTs and draws 9.12 W, measured from simulated activity of the routed netlist,
> which gives 9.34 uJ per image. Compared with a single shared array built on the same device, the pipeline has
> 4.2x the throughput and uses 32% less energy per image. It needs 4.5x fewer cycles per image than the fastest
> FINN folding we built (1,157 cycles), whose power is [TBD]. These results show that, for small quantized
> networks, giving each layer its own hardware improves both speed and energy.

### Style B: Problem-first

**What it is.** Opens with the problem (layers waiting for shared hardware), then the idea that removes it, then
the numbers.

**When to use.** When the reader may not see why the problem matters, or when the paper's title is about the
problem ("No Layer Left Waiting" is). Good for a general architecture audience.

**Example (about 200 words).**

> FPGA accelerators for convolutional neural networks often run all layers on one shared compute array. Layers then
> run one after another, and while one layer runs, the hardware sized for the others sits idle. We remove this
> wait for TinyCNV, a CIFAR-10 network with 4-bit weights and activations, on the AMD Zynq UltraScale+ ZU9EG. In
> our layer pipeline, every layer has its own hardware, sized so that each layer finishes one image every 256
> cycles. The first two convolutions use multiply-accumulate (MAC) units with weights fixed in lookup tables; the
> third packs four 4-bit MACs into each of 1,152 DSP48E2 slices; the first fully connected layer reads its weights
> from block RAM. We chose each step with Timeloop and analytical models before building the design. Built at
> 250 MHz, it uses 153.7k LUTs and classifies 976.6k images per second at 9.12 W, or 9.34 uJ per image, with power
> from simulated activity of the routed netlist. A single shared array on the same device needs 1,078 cycles and
> 13.8 uJ per image, and the fastest FINN build needs 1,157 cycles. The pipeline is 4.2x faster than the shared
> array and uses 32% less energy per image.

### Style C: Contribution-list

**What it is.** Short context, then the contributions stated one by one ("First, ... Second, ... Third, ..."),
then one sentence of results. Still one paragraph; no bullet points in the abstract itself.

**When to use.** When the paper has several separate techniques (here: layer pipeline, LUT MACs with fixed
weights, DSP packing, design exploration with Timeloop) and reviewers will look for each one.

**Example (about 200 words).**

> We describe a layer-pipelined accelerator for TinyCNV, a CIFAR-10 convolutional neural network with 4-bit
> weights and activations, on the AMD Zynq UltraScale+ ZU9EG. The paper makes three contributions. First, we give
> every layer its own hardware and balance the layers so that each finishes one image every 256 cycles, so no
> layer waits for another. Second, we fit each layer to the FPGA resource that suits it: Conv1 and Conv2 use
> lookup-table (LUT) multiply-accumulate (MAC) units with weights wired into logic, Conv3 packs four 4-bit MACs
> into each of 1,152 DSP48E2 slices with cascade chains of nine, and FC1 uses LUT MACs with weights in block RAM.
> Third, we show how the design steps were chosen with Timeloop and analytical models, and compare the modeled
> steps with the built design. Built at 250 MHz, the design uses 153.7k LUTs and reaches 976.6k images per second
> at 9.12 W (9.34 uJ per image, from simulated activity of the routed netlist). This is 4.2x the throughput of a
> single shared array with 32% less energy per image, and 4.5x fewer cycles per image than the fastest FINN build.

### Style D: Comparison-led

**What it is.** Built around the comparison with the baselines. It names the baselines early and gives the
numbers side by side.

**When to use.** When the reviewers' first question will be "is this better than FINN / a standard array?", e.g.
at an FPGA venue where FINN is well known.

**Example (about 185 words).**

> How much does a quantized CNN gain on an FPGA when every layer gets its own hardware instead of sharing one
> array? We answer this for TinyCNV, a CIFAR-10 network with 4-bit weights and activations, on the AMD Zynq
> UltraScale+ ZU9EG at 250 MHz. We built three designs after place and route: a single shared array, the fastest
> FINN folding, and our layer pipeline, in which each layer finishes one image every 256 cycles. The pipeline
> uses lookup-table multiply-accumulate (MAC) units with fixed weights for Conv1 and Conv2, 1,152 DSP48E2 slices
> with four 4-bit MACs each for Conv3, and block-RAM weights for FC1. It needs 256 cycles per image, against
> 1,078 for the shared array and 1,157 for FINN, and classifies 976.6k images per second. At 9.12 W, from
> simulated activity of the routed netlist, it uses 9.34 uJ per image, against 13.8 uJ for the shared array; FINN
> energy is [TBD]. The cost is area: 153.7k LUTs, against 33.0k for the shared array and 58.1k for FINN. Design
> steps were first explored with Timeloop and analytical models.

---

## 3. Common mistakes

| Mistake | Bad | Fixed |
|---|---|---|
| Hype instead of numbers | "We propose a revolutionary accelerator with unprecedented throughput." | "The accelerator classifies 976.6k images per second, 4.2x a single shared array on the same device." |
| Number without a baseline | "Our design reaches 9.34 uJ per image." | "Our design uses 9.34 uJ per image, 32% less than a single shared array (13.8 uJ)." |
| Hiding that a result is modeled | "The pipeline reaches 128 cycles per image." | "The model predicts 128 cycles per image; the built design reaches 256 cycles with fewer DSPs." |
| Claiming what was not measured | "It is more energy efficient than FINN." | "It needs 4.5x fewer cycles per image than FINN; FINN power is [TBD]." |
| Unclear method for power | "Power is 9.12 W." | "Power is 9.12 W, from simulated activity of the routed netlist." |
| Vague subject ("this", "it") | "This allows it to be faster." | "Giving each layer its own hardware lets all layers work at the same time." |
| Acronym soup | "Conv3 uses 4x MAC/DSP with PCIN cascades." | "Conv3 computes four 4-bit multiply-accumulates in each DSP48E2 and adds them in chains of nine DSPs." |
| Mixing tenses | "We build the design and it was 4.2x faster." | "We built the design; it is 4.2x faster than the shared array." |
| Missing takeaway | Ends on a number. | Ends with one sentence on what the numbers mean for small quantized networks. |
| Citations or figure refs in the abstract | "As shown in Fig. 1 [12], ..." | Remove; the abstract must stand alone. |

---

## 4. Checklist

- [ ] One paragraph, 150 to 250 words (count with `wc -w`, excluding LaTeX commands).
- [ ] Context, problem, approach, key numbers, takeaway are all present, in that order.
- [ ] Device (ZU9EG), clock (250 MHz), network (TinyCNV), precision (4-bit weights and activations), dataset
      (CIFAR-10) named.
- [ ] Every headline number has a baseline next to it.
- [ ] Every number matches Table "Built designs" in `ieeeconf.tex` exactly.
- [ ] Modeled results are called modeled; built results are called post-route.
- [ ] Power method stated (simulated activity of the routed netlist).
- [ ] No claim about FINN energy until FINN power is measured; `[TBD]` removed or the sentence dropped.
- [ ] Accuracy stated if the paper reports it (value: [TBD]).
- [ ] No citations, figures, equations, or undefined acronyms.
- [ ] No hype words (revolutionary, unprecedented, novel paradigm, game-changing, state-of-the-art without proof).
- [ ] Read aloud once: each sentence has one main idea.
