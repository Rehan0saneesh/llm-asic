// compiles firmware/rp2040/mos_bridge.c unchanged, with its main() renamed for the co-simulation harness
// (Verilator builds this file as C++, hence the C linkage)
#ifdef __cplusplus
extern "C" {
#endif
#define main bridge_main
#include "../mos_bridge.c"
#ifdef __cplusplus
}
#endif
