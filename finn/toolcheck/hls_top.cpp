// Smallest use of finn-hlslib: a 16-to-8-bit stream width converter. Including bnn-library.h
// makes Vitis HLS parse the whole library that FINN's HLS layers use.
#include "bnn-library.h"

void hls_top(hls::stream<ap_uint<16> > &in, hls::stream<ap_uint<8> > &out) {
#pragma HLS INTERFACE axis port=in
#pragma HLS INTERFACE axis port=out
#pragma HLS INTERFACE ap_ctrl_none port=return
  StreamingDataWidthConverter_Batch<16, 8, 4>(in, out, 1);
}

#ifdef TOOLCHECK_MAIN
#include <cstdio>
int main() {
  hls::stream<ap_uint<16> > in("in");
  hls::stream<ap_uint<8> > out("out");
  for (int i = 0; i < 4; i++) in.write(0x0201 + 0x0202 * i);
  hls_top(in, out);
  for (int i = 0; i < 8; i++)
    if (out.read() != i + 1) return 1;
  std::puts("PASS");
  return 0;
}
#endif
