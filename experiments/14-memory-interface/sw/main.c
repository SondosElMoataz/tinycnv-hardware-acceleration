// AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "RTL should be fully working flow including the memory interface from the fpga side ... make sure from that"
// Bare-metal program for the A53 (Vitis, platform from build/exp14/implement/system.xsa): the same register sequence as
// tb/tb_system.sv. Not run on a board. Images are put in DDR before it runs, e.g. from XSDB:
//   dow -data build/exp14/ddr_images.bin 0x0      (HWC bytes, 3,072 per image)
#include <stdint.h>
#include <stdio.h>
#include "xil_cache.h"

#define DMA      0xA0000000u    // dma.register_base
#define IMAGES_ADDR 0x00000000u // ddr.images_addr
#define LOGITS_ADDR 0x01000000u // ddr.logits_addr
#define IMAGES   16u

static void wr(uint32_t offset, uint32_t value) { *(volatile uint32_t *)(DMA + offset) = value; }
static uint32_t rd(uint32_t offset) { return *(volatile uint32_t *)(DMA + offset); }

int main(void) {
    Xil_DCacheFlushRange(IMAGES_ADDR, IMAGES * 3072);
    Xil_DCacheInvalidateRange(LOGITS_ADDR, IMAGES * 32);
    wr(0x30, 1); wr(0x48, LOGITS_ADDR); wr(0x58, IMAGES * 32);      // S2MM: run, destination, length (starts)
    wr(0x00, 1); wr(0x18, IMAGES_ADDR); wr(0x28, IMAGES * 3072);    // MM2S: run, source, length (starts)
    while (!(rd(0x34) & 2)) {}                                         // S2MM idle: all logits in DDR
    Xil_DCacheInvalidateRange(LOGITS_ADDR, IMAGES * 32);
    for (uint32_t n = 0; n < IMAGES; n++) {
        const uint8_t *p = (const uint8_t *)(uintptr_t)(LOGITS_ADDR + 32 * n);
        int best = 0, best_value = 0;
        for (int k = 0; k < 10; k++) {
            int32_t v = p[3 * k] | p[3 * k + 1] << 8 | p[3 * k + 2] << 16;
            v = (v << 8) >> 8;                                            // signed 24 bits
            if (k == 0 || v > best_value) { best = k; best_value = v; }
        }
        printf("image %lu: class %d\n", (unsigned long)n, best);
    }
    return 0;
}
