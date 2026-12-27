<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "spawn a new agent that create two md files __ai_abstract_introduction.md one abstract and another introduction that suggest multiple styles and examples guiding through techincal writing best practices" -->

# Writing the Introduction: "No Layer Left Waiting"

This is a writing guide, not the introduction itself. Pick one style below, adapt it, and check it against the
checklist at the end. Every number in the examples comes from `ieeeconf.tex` (tables "Modeled designs" and
"Built designs") and `figures/*.tex`. `[TBD]` marks a number we do not have yet. Citation keys in the examples
are the ones already in `refs.bib`.

Further reading (by name): Gopen and Swan, "The Science of Scientific Writing" (American Scientist, 1990);
Zobel, *Writing for Computer Science*; Simon Peyton Jones, "How to Write a Great Research Paper" (talk).

---

## 0. Chosen draft: Style A, short

<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "I want the smallest intro with first style like decrease each bullet point make it smaller direct sentence and same with each paragraph in __ai_introduction.md write it here first" then "write it" -->

> Low-bit CNNs fit well on FPGAs, because multipliers and memory can match the bit
> width~\cite{umuroglu2017finn,blott2018finnr}. TinyCNV uses 4-bit weights and activations on
> CIFAR-10~\cite{krizhevsky2009cifar}, and the whole network fits on one device.
>
> Most accelerators use one compute array that runs the layers in turn~\cite{chen2016eyeriss}. On the AMD Zynq
> UltraScale+ ZU9EG at 250 MHz, our shared array takes 1,078 cycles per image. The fastest FINN build takes 1,157.
>
> In a shared array, the layers wait for each other. A generic array also treats all layers the same, even though
> LUTs, DSPs and BRAM each suit different layers. Layer pipelining removes the
> wait~\cite{venieris2016fpgaconvnet,zhang2018dnnbuilder,shen2017maximizing}. How much it gains depends on how
> each layer is mapped.
>
> We give every layer its own hardware, and each layer finishes an image every 256 cycles.
> \Cref{fig:cycles-per-image-by-design-step} shows the design steps, from 80,974 cycles on a generic 8x8 array
> down to 256 in the built design.
>
> Our contributions are:
> - A TinyCNV layer pipeline on the ZU9EG that classifies 976.6k images/s at 250 MHz (Section III).
> - A mapping chosen per layer: LUT MACs for Conv1–2, packed DSPs for Conv3, and BRAM weights for FC1 (Section II).
> - A study of each design step in Timeloop and analytical models, checked against the built design
>   (\cref{tab:modeled-designs}).
> - A post-route comparison: 4.2x the shared array's throughput, 32% less energy per image, and 4.5x fewer cycles
>   than FINN (Section III).
>
> Section II covers the method, Section III the results, and Section IV concludes.

---

## 1. Rules

### The funnel

An introduction moves from wide to narrow. Each paragraph has one job:

1. **Area.** Why low-bit CNN inference on FPGAs matters (one paragraph, two to four sentences, with citations).
2. **Common practice.** How accelerators are usually built: one shared array that runs layers in turn
   (Eyeriss-style dataflows, FINN folding).
3. **Gap.** What that practice leaves on the table: while one layer runs, hardware for the others waits; a
   generic array also ignores that FPGAs have LUTs, DSPs and BRAM that suit different layers.
4. **Our approach.** One sentence that answers the gap: every layer gets its own hardware, sized so all layers
   finish an image in the same 256 cycles.
5. **Contributions.** A list (see below).
6. **Roadmap.** One or two sentences on how the paper is organized.

### The gap

- State the gap as a fact the reader can check, not as an opinion. "A shared array runs Conv1 to FC2 in turn, so
  it needs 1,078 cycles per image" is checkable; "existing designs are inefficient" is not.
- Name who has the gap and cite them. Layer pipelining is not new (fpgaConvNet, DNNBuilder, Shen et al.), so the
  gap must be specific: e.g. combining per-layer hardware with a per-layer choice of LUT MACs, DSP packing and
  BRAM weights for a 4-bit network on one device, built and measured post-route.
- Do not claim to be first unless you have checked. "To our knowledge" does not protect a wrong claim.

### Contributions as a list

- Three or four items. Each starts with a verb (We design / We show / We build / We compare).
- Each item is something a reviewer can check in a named section, table or figure.
- Put a number in at least one item.
- Do not list things that are not contributions ("We use Vivado").

### Roadmap

- One or two sentences, at the end: "Section II describes ..., Section III reports ..., Section IV concludes."
- Our paper currently has Methodology (II), Results (III), Conclusion (IV). Update the roadmap if a Related Work
  section is added.

### Referencing Figure 1

Fig. 1 (`fig:cycles-per-image-by-design-step`) shows cycles per image after each design step: generic 8x8 array
80,974 (built), network on chip 3,237, array per layer 1,728, DSP packing 432, LUT MACs 128 (all modeled), and the
built layer pipeline at 256 cycles, with the two built baselines (shared array 1,078, FINN 1,157) as a band.

- Refer to it in the text before it appears, with `\cref{fig:cycles-per-image-by-design-step}`.
- Tell the reader what to look at: "Fig. 1 shows that each design step cuts cycles per image, from 80,974 for a
  generic array to 256 for the built pipeline." Not "Fig. 1 shows our results."
- Use it as the paper's summary: the introduction can walk the x-axis in one or two sentences, and the
  Methodology sections then follow the same order.
- Explain the hollow/filled marks once (modeled vs. built), and say why the built point (256) is above the modeled
  one (128): the built design uses 1,152 DSPs instead of 2,496.

---

## 2. Styles

### Style A: Classic funnel

**What it is.** The six-paragraph funnel above, in order. The safe default for an IEEE conference.

**When to use.** Almost always. Choose another style only if you have a reason.

**Example.**

> Convolutional neural networks with low-bit weights and activations fit well on FPGAs, where multipliers and
> memory can be sized to the bit width~\cite{umuroglu2017finn,blott2018finnr}. Small networks such as TinyCNV,
> with 4-bit weights and activations on CIFAR-10~\cite{krizhevsky2009cifar}, can fit entirely on one device.
>
> A common way to build such an accelerator is one compute array that runs the layers in turn, with a dataflow
> chosen per layer~\cite{chen2016eyeriss}. On the AMD Zynq UltraScale+ ZU9EG, a single shared array we built at
> 250 MHz needs 1,078 cycles per image, and the fastest FINN folding needs 1,157.
>
> In a shared array, layers wait: while Conv3 runs, nothing else does. A generic array also treats every layer
> alike, although the FPGA offers LUTs, DSP48E2 slices and block RAM that suit different layers. Layer
> pipelining~\cite{venieris2016fpgaconvnet,zhang2018dnnbuilder,shen2017maximizing} removes the wait, but how far it
> goes for a 4-bit network depends on how each layer is mapped to these resources.
>
> We give every layer its own hardware and size it so that each layer finishes one image every 256 cycles.
> \Cref{fig:cycles-per-image-by-design-step} shows how we got there: starting from a generic 8x8 array at 80,974
> cycles per image, each design step (whole network on chip, one array per layer, DSP packing, LUT MACs) cuts the
> cycle count, first in Timeloop~\cite{parashar2019timeloop} and analytical models, then in the built design.
>
> Our contributions are:
> - A layer pipeline for TinyCNV on the ZU9EG in which every layer finishes one image every 256 cycles, giving
>   976.6k images/s at 250 MHz (Section III).
> - A per-layer mapping: LUT multiply-accumulate (MAC) units with weights in logic for Conv1 and Conv2, four 4-bit
>   MACs in each of 1,152 DSP48E2 slices with cascade chains of nine for Conv3, and LUT MACs with BRAM weights for
>   FC1 (Section II).
> - A design-step study with Timeloop and analytical models, compared against the built result (Section II,
>   \cref{tab:modeled-designs}).
> - A post-route comparison against a single shared array and FINN on the same device: 4.2x the throughput of the
>   shared array with 32% less energy per image (9.34 vs. 13.8 uJ), and 4.5x fewer cycles than FINN (Section III).
>
> Section II describes the workload, the design steps and the FINN baseline. Section III reports the modeled and
> built results, and Section IV concludes.

### Style B: Problem-first (title-led)

**What it is.** Opens directly on the problem the title names (layers waiting), using a concrete example, then
widens briefly to the area, then narrows again.

**When to use.** When the title states the problem, and you want the first paragraph to be memorable. Keep the
area paragraph short so the funnel is still there.

**Example (first two paragraphs; continue with contributions and roadmap as in Style A).**

> On a single shared compute array, a CNN runs one layer at a time. For TinyCNV on the AMD Zynq UltraScale+
> ZU9EG, this means 1,078 cycles per image at 250 MHz, and for most of those cycles the hardware sized for one
> layer is doing the work of another or sitting idle. The fastest FINN~\cite{umuroglu2017finn} folding we built is
> close, at 1,157 cycles.
>
> This paper asks what happens when no layer waits. We give each of TinyCNV's five layers its own hardware and
> balance them so that each finishes one image every 256 cycles. Because the weights and activations are 4-bit,
> each layer can use the FPGA resource that suits it: Conv1 and Conv2 use LUT multiply-accumulate units with the
> weights wired into logic, Conv3 packs four MACs into each of 1,152 DSP48E2 slices, and FC1 keeps its weights in
> block RAM. \Cref{fig:cycles-per-image-by-design-step} traces the design steps from a generic 8x8 array (80,974
> cycles per image) to the built pipeline (256 cycles), a 316x reduction.

### Style C: Numbers-first (result hook)

**What it is.** States the headline result in the first paragraph, then explains the context and the gap as the
reasons the result matters.

**When to use.** When the result is clear and easy to state, and the audience already knows the area (an FPGA
venue). Risky if reviewers need the context first.

**Example (first paragraph; continue with gap, contributions and roadmap).**

> We classify 976.6k CIFAR-10 images per second on an AMD Zynq UltraScale+ ZU9EG, using 9.34 uJ per image, with a
> TinyCNV network quantized to 4-bit weights and activations. The design is built and routed at 250 MHz, uses
> 153.7k LUTs and 1,152 DSP48E2 slices, and its 9.12 W is measured from simulated activity of the routed netlist.
> This is 4.2x the throughput of a single shared array on the same device, with 32% less energy per image, and
> 4.5x fewer cycles per image than the fastest FINN build (FINN power: [TBD]). The difference comes from one
> choice: every layer has its own hardware, so no layer waits for another.

### Style D: Question-led (comparison study)

**What it is.** Frames the paper as an answer to a question, then lists the designs compared. The contributions
are the answers.

**When to use.** When the paper is as much a study (modeled steps, three built designs) as a new design, or for a
course report where the comparison is the main point.

**Example (first paragraph and contributions).**

> How should a small 4-bit CNN be mapped onto a large FPGA? One option is a single compute array shared by all
> layers; another is FINN~\cite{umuroglu2017finn}, which builds one engine per layer and folds it to fit; a third is
> to give every layer its own hardware, matched to the LUTs, DSPs and block RAM it needs. We compare these options
> for TinyCNV on the ZU9EG, first with Timeloop~\cite{parashar2019timeloop} and analytical models
> (\cref{fig:cycles-per-image-by-design-step}), then with post-route builds at 250 MHz.
>
> We find that:
> - A layer pipeline where each layer finishes an image every 256 cycles needs 4.2x fewer cycles than the shared
>   array (1,078) and 4.5x fewer than FINN (1,157).
> - Packing four 4-bit MACs into each DSP48E2, in cascade chains of nine, lets Conv3 run on 1,152 DSPs.
> - The pipeline uses 32% less energy per image than the shared array (9.34 vs. 13.8 uJ), at the cost of 4.7x the
>   LUTs (153.7k vs. 33.0k).
> - The models predicted 128 cycles with 2,496 DSPs; the built design reaches 256 cycles with 1,152 DSPs.

---

## 3. Common mistakes

| Mistake | Bad | Fixed |
|---|---|---|
| Funnel too wide | "Artificial intelligence is changing the world." | "Low-bit CNNs fit well on FPGAs, where multipliers can be sized to the bit width." |
| Gap as opinion | "Existing accelerators are inefficient." | "A single shared array needs 1,078 cycles per image, because layers run one after another." |
| Overclaiming novelty | "We are the first to pipeline CNN layers on an FPGA." | "Building on layer pipelining [refs], we map each layer of a 4-bit CNN to the FPGA resource that suits it." |
| Contributions as prose | "We also did DSP packing and some Timeloop work and compared with FINN." | A list of three or four items, each starting with a verb and pointing to a section. |
| Contribution that is not one | "We implement the design in Vivado." | "We build the design post-route at 250 MHz and measure power from routed-netlist activity." |
| Figure referenced without a point | "Our results are shown in Fig. 1." | "Fig. 1 shows that each design step cuts cycles per image, from 80,974 to 256." |
| Figure referenced after it appears | Fig. 1 floats on page 1, first mentioned on page 3. | Mention Fig. 1 in the introduction's fourth paragraph. |
| Mixing modeled and built | "The pipeline reaches 128 cycles." | "The model predicts 128 cycles; the built design reaches 256." |
| Results in detail | Full resource table in the introduction. | Two or three headline numbers; the tables belong in Results. |
| Missing roadmap | Introduction ends on the last contribution. | "Section II describes ..., Section III reports ..., Section IV concludes." |
| Hype | "This novel paradigm delivers unprecedented efficiency." | "This uses 32% less energy per image than the shared array." |

---

## 4. Checklist

- [ ] Paragraphs follow the funnel: area, common practice, gap, approach, contributions, roadmap.
- [ ] Area paragraph is short (two to four sentences) and cited.
- [ ] Gap is a checkable statement with a number or a named limitation, and prior layer-pipelining work is cited.
- [ ] Approach stated in one sentence (every layer has its own hardware; one image per layer every 256 cycles).
- [ ] Contributions are a list of three or four verb-led items, each pointing to a section, table or figure.
- [ ] Fig. 1 is referenced with `\cref` before it appears, with a sentence saying what to see in it.
- [ ] Modeled vs. built is clear wherever a number appears.
- [ ] Headline numbers match the tables: 256 cycles, 976.6k images/s, 9.34 uJ, 1,078 and 1,157 cycles baselines.
- [ ] No energy claim against FINN until its power is measured ([TBD]).
- [ ] Roadmap matches the actual section order.
- [ ] No hype words (revolutionary, unprecedented, novel paradigm, game-changing).
- [ ] Every acronym defined on first use (MAC, LUT, DSP, BRAM).
- [ ] Introduction is about one column in IEEE two-column format (roughly 500 to 700 words).
