// Exercise the actual bindings with padded synthetic Core Video buffers.
// A Metal blit reads both textures after the caller releases the frame.
// Build and run on macOS as described in docs/hevc-apple.md.
#include "../native/video.m"
#include <assert.h>

static void check(OSType type) {
    @autoreleasepool {
        const size_t w = 318, h = 178;
        NSDictionary *attrs = @{
            (id)kCVPixelBufferMetalCompatibilityKey: @YES,
            (id)kCVPixelBufferIOSurfacePropertiesKey: @{}
        };
        CVPixelBufferRef b = NULL;
        assert(!CVPixelBufferCreate(NULL, w, h, type, (__bridge CFDictionaryRef)attrs, &b));
        const bool deep = ten_bit(b);
        const size_t width = w * (deep ? 2 : 1);
        const size_t pitch = (width + 255) & ~(size_t)255;
        assert(!CVPixelBufferLockBaseAddress(b, 0));
        for (size_t plane = 0; plane < 2; ++plane) {
            uint8_t *row = CVPixelBufferGetBaseAddressOfPlane(b, plane);
            for (size_t j = 0; j < (h >> plane); ++j) {
                for (size_t i = 0; i < width; ++i) row[i] = (uint8_t)(plane * 91 + i * 3 + j * 17);
                row += CVPixelBufferGetBytesPerRowOfPlane(b, plane);
            }
        }
        assert(!CVPixelBufferUnlockBaseAddress(b, 0));

        // Padded planes, including a short last band. Read the same
        // surface again afterwards to check the lock lifetime.
        const size_t size = width * (h + h/2);
        uint8_t *whole = malloc(size), *bands = malloc(size);
        assert(whole && bands && bbvt_lock(b, 0));
        assert(!bbvt_rows(b, 3, 0, bands, width));
        assert(!bbvt_rows(b, 0, h - 1, bands, 2*width));
        assert(!bbvt_rows(b, 1, 0, bands, width - 1));
        size_t used = 0;
        for (size_t plane = 0; plane < 3; ++plane) {
            const size_t height = plane ? h/2 : h;
            for (size_t row = 0; row < height; row += 13) {
                size_t rows = height - row < 13 ? height - row : 13;
                size_t n = rows * (plane ? width/2 : width);
                assert(bbvt_rows(b, plane, row, bands + used, n));
                used += n;
            }
        }
        assert(bbvt_unlock(b) && used == size);
        assert(bbvt_planar(b, whole, size, 0) && !memcmp(whole, bands, size));
        free(whole);
        free(bands);

        CVMetalTextureCacheRef cache = bbvt_cache();
        assert(cache && !bbvt_texture(cache, b, 2));
        CVMetalTextureRef handles[2];
        for (size_t i = 0; i < 2; ++i) {
            handles[i] = bbvt_texture(cache, b, i);
            assert(handles[i]);
            bbvt_retain(b);
        }
        bbvt_release(b);
        bbvt_flush_cache(cache);
        bbvt_drop_cache(cache);

        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        id<MTLCommandQueue> queue = [device newCommandQueue];
        id<MTLCommandBuffer> commands = [queue commandBuffer];
        id<MTLBlitCommandEncoder> blit = [commands blitCommandEncoder];
        id<MTLBuffer> out = [device newBufferWithLength:pitch * (h + h/2) options:MTLResourceStorageModeShared];
        assert(out && blit);
        for (size_t i = 0; i < 2; ++i) {
            id<MTLTexture> t = (__bridge id<MTLTexture>)(void *)(uintptr_t)bbvt_metal(handles[i]);
            assert(t.width == (w >> i) && t.height == (h >> i));
            const MTLPixelFormat fmt = deep
                ? (i ? MTLPixelFormatRG16Unorm : MTLPixelFormatR16Unorm)
                : (i ? MTLPixelFormatRG8Unorm : MTLPixelFormatR8Unorm);
            assert(t.pixelFormat == fmt);
            [blit copyFromTexture:t sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, 0, 0)
                       sourceSize:MTLSizeMake(t.width, t.height, 1) toBuffer:out
                destinationOffset:i*h*pitch destinationBytesPerRow:pitch destinationBytesPerImage:0];
        }
        [blit endEncoding];
        [commands commit];
        [commands waitUntilCompleted];
        assert(commands.status == MTLCommandBufferStatusCompleted);
        for (size_t plane = 0; plane < 2; ++plane) {
            bbvt_drop_texture(handles[plane]);
            bbvt_release(b);
            const uint8_t *row = (const uint8_t *)out.contents + plane*h*pitch;
            for (size_t j = 0; j < (h >> plane); ++j) {
                for (size_t i = 0; i < width; ++i) assert(row[i] == (uint8_t)(plane * 91 + i * 3 + j * 17));
                row += pitch;
            }
        }
    }
}

int main(void) {
    check(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange);
    check(kCVPixelFormatType_420YpCbCr8BiPlanarFullRange);
    check(kCVPixelFormatType_420YpCbCr10BiPlanarVideoRange);
    check(kCVPixelFormatType_420YpCbCr10BiPlanarFullRange);
}
