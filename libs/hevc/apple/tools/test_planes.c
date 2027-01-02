// Portable check for the one hardware download path. Use a different
// padding on each input plane and low padding bits on 10-bit input.
#include "../native/planes.h"
#include <assert.h>
#include <stdlib.h>

static void sample(uint8_t *p, size_t at, unsigned x, bool deep, bool src) {
    if (!deep) p[at] = (uint8_t)x;
    else {
        uint16_t v = x & 1023;
        if (src) v = (v << 6) | 63;
        memcpy(p + 2*at, &v, sizeof v);
    }
}

static void check(size_t w, size_t h, bool deep, bool padded) {
    const size_t unit = deep ? 2 : 1;
    const size_t sy = w*unit + (padded ? 18 : 0);
    const size_t sc = w*unit + (padded ? 34 : 0);
    const size_t n = w*h;
    uint8_t *y = calloc(h, sy), *uv = calloc(h/2, sc), *want = malloc(n*unit*3/2);
    assert(y && uv && want);
    for (size_t j = 0; j < h; ++j) {
        for (size_t i = 0; i < w; ++i) {
            unsigned x = (unsigned)(i*77 + j*17);
            sample(y + j*sy, i, x, deep, true);
            sample(want, j*w+i, x, deep, false);
            if (j < h/2) {
                sample(uv + j*sc, i, x+19, deep, true);
                sample(want, n + (i%2)*n/4 + j*(w/2) + i/2, x+19, deep, false);
            }
        }
    }
    for (int luma = 0; luma <= 1; ++luma) {
        size_t bytes = luma ? n*unit : n*unit*3/2;
        uint8_t *got = malloc(bytes);
        assert(got);
        bbvt_planes(got, y, sy, luma ? NULL : uv, sc, w, h, deep);
        assert(!memcmp(got, want, bytes));
        memset(got, 0xff, bytes);
        size_t at = 0;
        for (unsigned plane = 0; plane < (luma ? 1u : 3u); ++plane) {
            size_t width = plane ? w/2 : w, height = plane ? h/2 : h;
            size_t stride = plane ? sc : sy;
            for (size_t j = 0; j < height; j += 17) {
                size_t rows = height-j < 17 ? height-j : 17;
                bbvt_band(got + at, (plane ? uv : y) + j*stride, stride, width, rows, plane, deep);
                at += rows * width * unit;
            }
        }
        assert(at == bytes && !memcmp(got, want, bytes));
        free(got);
    }
    free(want);
    free(uv);
    free(y);
}

int main(void) {
    for (int deep = 0; deep <= 1; ++deep) {
        for (int padded = 0; padded <= 1; ++padded) {
            check(2, 2, deep, padded);
            check(318, 178, deep, padded);
            check(3840, 3840, deep, padded);
        }
    }
}
