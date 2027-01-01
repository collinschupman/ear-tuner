#include "platform/macos/audio_callback.h"

#include "ear_tuner/audio_block_processor.h"

#include <time.h>
#include <cmath>
#include <cstring>

namespace {

struct Channel {
    float *mSamples = nullptr;
    uint32_t mStride = 0;
    uint32_t mFrames = 0;
};

Channel FindChannel(const AudioBufferList *buffers, uint32_t channel)
{
    if (!buffers) {
        return {};
    }
    for (uint32_t index = 0; index < buffers->mNumberBuffers; ++index) {
        const auto &buffer = buffers->mBuffers[index];
        if (channel < buffer.mNumberChannels) {
            if (!buffer.mData || buffer.mDataByteSize % sizeof(float) != 0) {
                return {};
            }
            const auto samples = buffer.mDataByteSize / sizeof(float);
            if (samples % buffer.mNumberChannels != 0 || samples < buffer.mNumberChannels) {
                return {};
            }
            return {static_cast<float *>(buffer.mData) + channel, buffer.mNumberChannels,
                    static_cast<uint32_t>(samples / buffer.mNumberChannels)};
        }
        channel -= buffer.mNumberChannels;
    }
    return {};
}

}  // namespace

void CoreAudioState::RecordCallback(uint32_t frames, uint64_t elapsedNanoseconds)
{
    static_assert(std::atomic<uint64_t>::is_always_lock_free);
    // The device IOProc is the sole writer; diagnostics only read these counters.
    if (elapsedNanoseconds > mMaximumNanoseconds.load(std::memory_order_relaxed)) {
        mMaximumNanoseconds.store(elapsedNanoseconds, std::memory_order_relaxed);
    }
    if (elapsedNanoseconds * mSampleRate > frames * 1e9) {
        mDeadlineMisses.fetch_add(1, std::memory_order_relaxed);
    }
    mCallbacks.fetch_add(1, std::memory_order_relaxed);
}

OSStatus ProcessCoreAudio(AudioDeviceID, const AudioTimeStamp *, const AudioBufferList *input,
                          const AudioTimeStamp *, AudioBufferList *output, const AudioTimeStamp *,
                          void *context)
{
    const auto started = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
    auto &state = *static_cast<CoreAudioState *>(context);
    if (output) {
        for (uint32_t index = 0; index < output->mNumberBuffers; ++index) {
            const auto &buffer = output->mBuffers[index];
            if (buffer.mData) {
                std::memset(buffer.mData, 0, buffer.mDataByteSize);
            }
        }
        if (state.mBufferError.load(std::memory_order_relaxed)) {
            return noErr;
        }
    }
    const auto leftIn = FindChannel(input, 0);
    const auto rightIn = FindChannel(input, 1);
    const auto leftOut = FindChannel(output, 0);
    const auto rightOut = FindChannel(output, 1);
    const auto frames = leftOut.mFrames;
    if (!leftIn.mSamples || !rightIn.mSamples || !leftOut.mSamples || !rightOut.mSamples ||
        !frames || frames > CoreAudioState::kMaximumFrames || rightOut.mFrames != frames ||
        leftIn.mFrames != frames || rightIn.mFrames != frames) {
        state.mBufferError.store(true, std::memory_order_relaxed);
        return noErr;
    }
    for (uint32_t frame = 0; frame < frames; ++frame) {
        state.mLeft[frame] = leftIn.mSamples[frame * leftIn.mStride];
        state.mRight[frame] = rightIn.mSamples[frame * rightIn.mStride];
    }
#ifdef EAR_TUNER_MAC_FILTER_TEST
    state.mProcessor.SelectBilinear(state.mBilinear &&
                                    state.mBilinear->load(std::memory_order_relaxed));
#endif
    ProcessAudioBlock(state.mControl, state.mProcessor, state.mLeft.data(), state.mRight.data(),
                      state.mLeft.data(), state.mRight.data(), frames,
                      static_cast<float>(state.mSampleRate));
    if (state.mProbeEnabled) {
        uint32_t dry = 0;
        uint32_t boosted = 0;
        for (uint32_t frame = 0; frame < frames; ++frame) {
            const auto left = leftIn.mSamples[frame * leftIn.mStride];
            const auto right = rightIn.mSamples[frame * rightIn.mStride];
            if (std::abs(left) < 0.0001f || std::abs(right) < 0.0001f) {
                continue;
            }
            dry += state.mLeft[frame] == left && state.mRight[frame] == right;
            boosted += std::abs(state.mLeft[frame]) > 1.25f * std::abs(left) &&
                       std::abs(state.mRight[frame]) > 1.25f * std::abs(right);
        }
        state.mDryFrames.fetch_add(dry, std::memory_order_relaxed);
        state.mBoostedFrames.fetch_add(boosted, std::memory_order_relaxed);
    }
    for (uint32_t frame = 0; frame < frames; ++frame) {
        leftOut.mSamples[frame * leftOut.mStride] = state.mLeft[frame];
        rightOut.mSamples[frame * rightOut.mStride] = state.mRight[frame];
    }
    state.RecordCallback(frames, clock_gettime_nsec_np(CLOCK_UPTIME_RAW) - started);
    return noErr;
}
