// VideoToolbox owns the compressed buffers after submission. The callback
// never refers to Blood storage. Each requested sample has its own slot.
// See VTDecompressionSessionDecodeFrame and VTDecompressionSessionWaitForAsynchronousFrames.
#import <Foundation/Foundation.h>
#import <VideoToolbox/VideoToolbox.h>
#import <CoreVideo/CVPixelBufferIOSurface.h>
#import <Metal/Metal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef struct {
    uint64_t width, height, depth, full, length, scale;
} Format;

typedef struct {
    CMTime expected;
    CVPixelBufferRef image;
} Slot;

typedef struct {
    VTDecompressionSessionRef session;
    CMVideoFormatDescriptionRef description;
    Format format;
    OSType pixels;
    Slot slots[24]; // Window in extract.blood
    atomic_int failure;
    bool verified;
} Decoder;

static _Thread_local char reason[256];

static int32_t reject(const char *what, int32_t status) {
    if (status) snprintf(reason, sizeof reason, "VideoToolbox: %s (%d)", what, status);
    else snprintf(reason, sizeof reason, "VideoToolbox: %s", what);
    return 0;
}

size_t bbvt_error(uint8_t *out, size_t size) {
    size_t n = strlen(reason);
    if (n > size) n = size;
    if (n) memcpy(out, reason, n);
    return n;
}

enum { DROPPED = 1, WRONG_TIME, WRONG_SURFACE };

static void note_failure(Decoder *v, int32_t status) {
    int clear = 0;
    atomic_compare_exchange_strong(&v->failure, &clear, status);
}

static void receive(void *context, void *ref, OSStatus status, VTDecodeInfoFlags flags,
                    CVImageBufferRef image, CMTime pts, CMTime duration) {
    (void)duration;
    Decoder *v = context;
    Slot *slot = ref;
    if (status) {
        note_failure(v, status);
        return;
    }
    if (!slot) return; // reference only
    if (!image || (flags & kVTDecodeInfo_FrameDropped)) {
        note_failure(v, DROPPED);
    } else if (!CMTIME_IS_NUMERIC(pts) || CMTimeCompare(pts, slot->expected) != 0 || slot->image) {
        note_failure(v, WRONG_TIME);
    } else if (CVPixelBufferGetPixelFormatType(image) != v->pixels ||
               CVPixelBufferGetPlaneCount(image) != 2 ||
               CVPixelBufferGetWidth(image) != v->format.width ||
               CVPixelBufferGetHeight(image) != v->format.height ||
               !CVPixelBufferGetIOSurface(image)) {
        note_failure(v, WRONG_SURFACE);
    } else {
        // This is the only writer to this slot. Blood waits before taking it.
        slot->image = CVPixelBufferRetain(image);
    }
}

static void end_session(Decoder *v) {
    if (v->session) {
        VTDecompressionSessionWaitForAsynchronousFrames(v->session);
        VTDecompressionSessionInvalidate(v->session);
        CFRelease(v->session);
        v->session = NULL;
    }
}

void bbvt_close(Decoder *v) {
    end_session(v);
    for (size_t i = 0; i < sizeof v->slots / sizeof *v->slots; ++i)
        if (v->slots[i].image) CVPixelBufferRelease(v->slots[i].image);
    if (v->description) CFRelease(v->description);
    free(v);
}

// A fresh session for open-GOP and backwards random access. Reuse the
// immutable format description, but retire the old reference pictures
// before claiming another hardware decoder. Even a pair needs at most two.
int32_t bbvt_restart(Decoder *v) {
    @autoreleasepool {
        end_session(v);
        atomic_store(&v->failure, 0);
        v->verified = false;
        NSDictionary *spec = @{(id)kVTVideoDecoderSpecification_RequireHardwareAcceleratedVideoDecoder: @YES};
        NSDictionary *attributes = @{
            (id)kCVPixelBufferPixelFormatTypeKey: @(v->pixels),
            (id)kCVPixelBufferMetalCompatibilityKey: @YES,
            (id)kCVPixelBufferIOSurfacePropertiesKey: @{}
        };
        VTDecompressionOutputCallbackRecord callback = {receive, v};
        OSStatus r = VTDecompressionSessionCreate(NULL, v->description, (__bridge CFDictionaryRef)spec,
            (__bridge CFDictionaryRef)attributes, &callback, &v->session);
        if (r) return reject("no hardware HEVC session for this format", r);
        return 1;
    }
}

Decoder *bbvt_open(const Format *fmt, const uint8_t *vps, size_t nv, const uint8_t *sps, size_t ns,
                   const uint8_t *pps, size_t np) {
    @autoreleasepool {
        Decoder *v = calloc(1, sizeof *v);
        if (!v) { reject("cannot allocate a decoder", 0); return NULL; }
        atomic_init(&v->failure, 0);
        v->format = *fmt;
        v->pixels = fmt->depth == 8
            ? (fmt->full ? kCVPixelFormatType_420YpCbCr8BiPlanarFullRange : kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)
            : (fmt->full ? kCVPixelFormatType_420YpCbCr10BiPlanarFullRange : kCVPixelFormatType_420YpCbCr10BiPlanarVideoRange);
        const uint8_t *sets[] = {vps, sps, pps};
        const size_t lengths[] = {nv, ns, np};
        NSDictionary *ext = @{(id)kCMFormatDescriptionExtension_FullRangeVideo: @(fmt->full != 0)};
        OSStatus r = CMVideoFormatDescriptionCreateFromHEVCParameterSets(NULL, 3, sets, lengths,
            (int)fmt->length, (__bridge CFDictionaryRef)ext, &v->description);
        if (r) { reject("cannot read HEVC parameter sets", r); bbvt_close(v); return NULL; }
        if (!bbvt_restart(v)) { bbvt_close(v); return NULL; }
        return v;
    }
}

int32_t bbvt_submit(Decoder *v, const uint8_t *src, size_t length, int64_t pts, int64_t dts,
                    uint64_t duration, int32_t sync, int32_t ticket) {
    if (ticket < -1 || ticket >= (int32_t)(sizeof v->slots / sizeof *v->slots))
        return reject("invalid picture slot", 0);
    const int32_t scale = (int32_t)v->format.scale;
    CMSampleTimingInfo timing = {CMTimeMake((int64_t)duration, scale), CMTimeMake(pts, scale), CMTimeMake(dts, scale)};
    Slot *slot = ticket < 0 ? NULL : &v->slots[ticket];
    if (slot && slot->image) return reject("picture slot still in use", 0);
    if (slot) slot->expected = timing.presentationTimeStamp;
    // An async decoder may hold the sample beyond the FFI call. Copy only
    // the compressed access unit, never an entire stream or a decoded plane.
    CMBlockBufferRef block = NULL;
    CMSampleBufferRef sample = NULL;
    OSStatus r = CMBlockBufferCreateWithMemoryBlock(NULL, NULL, length, NULL, NULL, 0, length,
                                                    kCMBlockBufferAssureMemoryNowFlag, &block);
    if (!r) r = CMBlockBufferReplaceDataBytes(src, block, 0, length);
    if (!r) r = CMSampleBufferCreateReady(NULL, block, v->description, 1, 1, &timing, 1, &length, &sample);
    if (block) CFRelease(block);
    if (r) return reject("cannot make a compressed sample", r);
    if (!sync) {
        CFArrayRef array = CMSampleBufferGetSampleAttachmentsArray(sample, true);
        if (!array || !CFArrayGetCount(array)) { CFRelease(sample); return reject("missing sample attachments", 0); }
        CFMutableDictionaryRef flags = (CFMutableDictionaryRef)CFArrayGetValueAtIndex(array, 0);
        CFDictionarySetValue(flags, kCMSampleAttachmentKey_NotSync, kCFBooleanTrue);
    }
    VTDecodeFrameFlags flags = kVTDecodeFrame_EnableAsynchronousDecompression;
    if (!slot) flags |= kVTDecodeFrame_DoNotOutputFrame;
    VTDecodeInfoFlags info = 0;
    r = VTDecompressionSessionDecodeFrame(v->session, sample, flags, slot, &info);
    CFRelease(sample);
    if (r) return reject("HEVC decode failed", r);
    if (slot && (info & kVTDecodeInfo_FrameDropped)) return reject("requested frame dropped", 0);
    return 1;
}

int32_t bbvt_wait(Decoder *v) {
    OSStatus r = VTDecompressionSessionWaitForAsynchronousFrames(v->session);
    if (r) return reject("failed to drain hardware decoder", r);
    const int32_t status = atomic_load(&v->failure);
    switch (status) {
        case 0: break;
        case DROPPED: return reject("missing or dropped picture", 0);
        case WRONG_TIME: return reject("duplicate or mistimed picture", 0);
        case WRONG_SURFACE: return reject("unexpected pixel format, dimensions or backing", 0);
        default: return reject("asynchronous decode failed", status);
    }
    if (!v->verified) {
        CFTypeRef actual = NULL;
        r = VTSessionCopyProperty(v->session, kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder,
                                  NULL, &actual);
        v->verified = !r && actual && CFEqual(actual, kCFBooleanTrue);
        if (actual) CFRelease(actual);
        if (!v->verified) return reject("hardware decoding could not be verified", r);
    }
    return 1;
}

CVPixelBufferRef bbvt_take(Decoder *v, uint64_t ticket) {
    if (!v->verified || ticket >= sizeof v->slots / sizeof *v->slots || !v->slots[ticket].image) {
        reject("missing hardware picture after waiting", 0);
        return NULL;
    }
    CVPixelBufferRef image = v->slots[ticket].image;
    v->slots[ticket].image = NULL;
    return image;
}

void bbvt_retain(CVPixelBufferRef b) { CVPixelBufferRetain(b); }
void bbvt_release(CVPixelBufferRef b) { CVPixelBufferRelease(b); }

#include "planes.h"

static bool ten_bit(CVPixelBufferRef b) {
    OSType type = CVPixelBufferGetPixelFormatType(b);
    return type == kCVPixelFormatType_420YpCbCr10BiPlanarVideoRange ||
           type == kCVPixelFormatType_420YpCbCr10BiPlanarFullRange;
}

int32_t bbvt_lock(CVPixelBufferRef b, int32_t luma) {
    const size_t w = CVPixelBufferGetWidth(b), h = CVPixelBufferGetHeight(b);
    const bool deep = ten_bit(b);
    const size_t row = w * (deep ? 2 : 1);
    if (!w || !h || (w & 1) || (h & 1) ||
        CVPixelBufferGetWidthOfPlane(b, 0) != w || CVPixelBufferGetHeightOfPlane(b, 0) != h ||
        CVPixelBufferGetWidthOfPlane(b, 1) != w/2 || CVPixelBufferGetHeightOfPlane(b, 1) != h/2)
        return reject("inconsistent plane sizes", 0);
    CVReturn r = CVPixelBufferLockBaseAddress(b, kCVPixelBufferLock_ReadOnly);
    if (r) return reject("cannot read the decoded surface", r);
    const uint8_t *y = CVPixelBufferGetBaseAddressOfPlane(b, 0);
    const uint8_t *uv = luma ? NULL : CVPixelBufferGetBaseAddressOfPlane(b, 1);
    const size_t sy = CVPixelBufferGetBytesPerRowOfPlane(b, 0);
    const size_t sc = CVPixelBufferGetBytesPerRowOfPlane(b, 1);
    const bool aligned = !deep || !(((uintptr_t)y | (uintptr_t)uv | sy | sc) & 1);
    if (!y || (!luma && !uv) || sy < row || sc < row || !aligned) {
        CVPixelBufferUnlockBaseAddress(b, kCVPixelBufferLock_ReadOnly);
        return reject("invalid plane data or pitch", 0);
    }
    return 1;
}

int32_t bbvt_unlock(CVPixelBufferRef b) {
    CVReturn r = CVPixelBufferUnlockBaseAddress(b, kCVPixelBufferLock_ReadOnly);
    return r ? reject("cannot unlock decoded surface", r) : 1;
}

int32_t bbvt_planar(CVPixelBufferRef b, uint8_t *out, size_t size, int32_t luma) {
    const size_t w = CVPixelBufferGetWidth(b), h = CVPixelBufferGetHeight(b);
    const bool deep = ten_bit(b);
    const size_t n = w * h * (deep ? 2 : 1);
    if (size != n + (luma ? 0 : n/2) || (deep && ((uintptr_t)out & 1)))
        return reject("invalid planar output", 0);
    if (!bbvt_lock(b, luma)) return 0;
    bbvt_planes(out, CVPixelBufferGetBaseAddressOfPlane(b, 0), CVPixelBufferGetBytesPerRowOfPlane(b, 0),
        luma ? NULL : CVPixelBufferGetBaseAddressOfPlane(b, 1), CVPixelBufferGetBytesPerRowOfPlane(b, 1),
        w, h, deep);
    return bbvt_unlock(b);
}

// One lock covers all three planes and all writes for this picture.
int32_t bbvt_rows(CVPixelBufferRef b, uint64_t plane, uint64_t first, uint8_t *out, size_t size) {
    const size_t input = plane ? 1 : 0;
    const bool deep = ten_bit(b);
    const size_t w = CVPixelBufferGetWidthOfPlane(b, input), h = CVPixelBufferGetHeightOfPlane(b, input);
    const size_t row = w * (deep ? 2 : 1);
    if (plane > 2 || !row || first >= h || !size || size % row || size / row > h - first ||
        (deep && ((uintptr_t)out & 1))) return reject("invalid planar row range", 0);
    const uint8_t *p = CVPixelBufferGetBaseAddressOfPlane(b, input);
    const size_t stride = CVPixelBufferGetBytesPerRowOfPlane(b, input);
    if (!p) return reject("missing plane data", 0);
    bbvt_band(out, p + first*stride, stride, w, size / row, (unsigned)plane, deep);
    return 1;
}

// No pixel lock, staging buffer or copy is needed for a GPU consumer.
CVMetalTextureCacheRef bbvt_cache(void) {
    @autoreleasepool {
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        if (!device) { reject("no default Metal device", 0); return NULL; }
        CVMetalTextureCacheRef cache = NULL;
        CVReturn r = CVMetalTextureCacheCreate(NULL, NULL, device, NULL, &cache);
        if (r) { reject("cannot create a Metal texture cache", r); return NULL; }
        return cache;
    }
}

CVMetalTextureRef bbvt_texture(CVMetalTextureCacheRef cache, CVPixelBufferRef b, uint64_t plane) {
    @autoreleasepool {
        if (plane > 1) { reject("no such plane", 0); return NULL; }
        MTLPixelFormat format = ten_bit(b)
            ? (plane ? MTLPixelFormatRG16Unorm : MTLPixelFormatR16Unorm)
            : (plane ? MTLPixelFormatRG8Unorm : MTLPixelFormatR8Unorm);
        CVMetalTextureRef texture = NULL;
        CVReturn r = CVMetalTextureCacheCreateTextureFromImage(NULL, cache, b, NULL, format,
            CVPixelBufferGetWidthOfPlane(b, plane), CVPixelBufferGetHeightOfPlane(b, plane), plane, &texture);
        if (r || !texture || !CVMetalTextureGetTexture(texture)) {
            if (texture) CFRelease(texture);
            reject("cannot bind a decoded plane to Metal", r);
            return NULL;
        }
        return texture;
    }
}

uint64_t bbvt_metal(CVMetalTextureRef texture) {
    @autoreleasepool { return (uintptr_t)(__bridge void *)CVMetalTextureGetTexture(texture); }
}

void bbvt_drop_texture(CVMetalTextureRef texture) { CFRelease(texture); }
void bbvt_flush_cache(CVMetalTextureCacheRef cache) { CVMetalTextureCacheFlush(cache, 0); }
void bbvt_drop_cache(CVMetalTextureCacheRef cache) { CFRelease(cache); }
