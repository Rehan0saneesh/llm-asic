// Behavioral model of the large hardwired ROM macros (weights, group multipliers, requant constants) for
// simulating the full Nemotron 3 Nano configuration. It reads the compiled ROM image directly (mmap), mapping the
// chip's word address (L rows x 1 column per word) onto the image's bank layout (rows never split across banks).
// In silicon these are foundry mask-ROM macros whose bit patterns are exactly what this model returns.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <string>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>
#include "svdpi.h"

namespace {
struct Desc {
    uint64_t wbase, kbase, rqbase, rows, cols, ng;
    uint64_t byte_off, rpb, gs_off;
    int64_t file, gfile;
};
std::vector<Desc> D;
std::vector<const uint8_t*> F;
const uint32_t* RQ = nullptr;
uint64_t NRQ = 0;
int L = 0;
const uint64_t BANK_BYTES = 65536;
bool inited = false;

const uint8_t* map_file(const std::string& p, uint64_t* sz) {
    int fd = open(p.c_str(), O_RDONLY);
    if (fd < 0) { fprintf(stderr, "mos_rom_dpi: cannot open %s\n", p.c_str()); exit(2); }
    struct stat st; fstat(fd, &st);
    void* m = mmap(nullptr, st.st_size ? st.st_size : 1, PROT_READ, MAP_SHARED, fd, 0);
    if (m == MAP_FAILED) { perror("mmap"); exit(2); }
    if (sz) *sz = st.st_size;
    return (const uint8_t*)m;
}

void init() {
    if (inited) return;
    inited = true;
    FILE* f = fopen("wdesc.bin", "rb");
    if (!f) { fprintf(stderr, "mos_rom_dpi: wdesc.bin missing\n"); exit(2); }
    int64_t hdr[3];
    if (fread(hdr, 8, 3, f) != 3) exit(2);
    uint64_t nt = hdr[0], nf = hdr[2];
    L = (int)hdr[1];
    for (uint64_t i = 0; i < nf; i++) {
        int64_t n; if (fread(&n, 8, 1, f) != 1) exit(2);
        std::string p(n, '\0'); if (fread(&p[0], 1, n, f) != (size_t)n) exit(2);
        F.push_back(map_file(p, nullptr));
    }
    D.resize(nt);
    for (uint64_t i = 0; i < nt; i++) {
        int64_t v[11]; if (fread(v, 8, 11, f) != 11) exit(2);
        D[i] = Desc{(uint64_t)v[0], (uint64_t)v[1], (uint64_t)v[2], (uint64_t)v[3], (uint64_t)v[4], (uint64_t)v[5],
                    (uint64_t)v[6], (uint64_t)v[7], (uint64_t)v[8], v[9], v[10]};
    }
    fclose(f);
    uint64_t sz; RQ = (const uint32_t*)map_file("rq.bin", &sz); NRQ = sz / 4;
}

// last descriptor whose base (member) <= a
template <typename M> const Desc* find(uint64_t a, M mem) {
    size_t lo = 0, hi = D.size();
    while (hi - lo > 1) { size_t mid = (lo + hi) / 2; if (D[mid].*mem <= a) lo = mid; else hi = mid; }
    return &D[lo];
}

inline int nib(const Desc* t, uint64_t r, uint64_t j) {
    if (r >= t->rows) return 0;
    uint64_t bank = r / t->rpb, off = (r % t->rpb) * t->cols + j;
    uint8_t b = F[t->file][t->byte_off + bank * BANK_BYTES + off / 2];
    return (off & 1) ? (b >> 4) : (b & 0xF);
}
}  // namespace

extern "C" void mos_wrom_read(long long a, svBitVecVal* d) {
    init();
    const Desc* t = find((uint64_t)a, &Desc::wbase);
    uint64_t rel = a - t->wbase, rb = rel / t->cols, j = rel % t->cols;
    int nw = (4 * L + 31) / 32;
    for (int w = 0; w < nw; w++) d[w] = 0;
    for (int l = 0; l < L; l++) d[(4 * l) / 32] |= (uint32_t)nib(t, rb * L + l, j) << ((4 * l) % 32);
}

extern "C" void mos_krom_read(long long a, svBitVecVal* d) {
    init();
    const Desc* t = find((uint64_t)a, &Desc::kbase);
    uint64_t rel = a - t->kbase, rb = rel / t->ng, g = rel % t->ng;
    int nw = (8 * L + 31) / 32;
    for (int w = 0; w < nw; w++) d[w] = 0;
    for (int l = 0; l < L; l++) {
        uint64_t r = rb * L + l;
        uint32_t k = r < t->rows ? F[t->gfile][t->gs_off + r * t->ng + g] : 0;
        d[(8 * l) / 32] |= k << ((8 * l) % 32);
    }
}

extern "C" int mos_rq_read(long long a) {
    init();
    return (uint64_t)a < NRQ ? (int)RQ[a] : 0;
}
