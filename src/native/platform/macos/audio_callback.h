#pragma once

#include "ear_tuner/control_state.h"
#include "ear_tuner/ear_tuner_processor.h"
#include "ear_tuner/realtime.h"

#include <CoreAudio/CoreAudio.h>

#include <array>
#include <atomic>
#include <cstdint>

struct CoreAudioState {
    static constexpr uint32_t kMaximumFrames = 16384;
    EarTunerControlState mControl;
    EarTunerProcessor mProcessor;
#ifdef EAR_TUNER_MAC_FILTER_TEST
    const std::atomic<bool> *mBilinear = nullptr;
#endif
    double mSampleRate = 48000;
    std::array<float, kMaximumFrames> mLeft{};
    std::array<float, kMaximumFrames> mRight{};
    std::atomic<uint32_t> mCallbacks{0};
    std::atomic<uint64_t> mMaximumNanoseconds{0};
    std::atomic<uint32_t> mDeadlineMisses{0};

    void RecordCallback(uint32_t frames, uint64_t elapsedNanoseconds) EAR_TUNER_NONBLOCKING;

    // Enabled before device start only for the opt-in live smoke test.
    bool mProbeEnabled = false;
    std::atomic<uint32_t> mDryFrames{0};
    std::atomic<uint32_t> mBoostedFrames{0};
    // A fatal buffer error remains latched until the runtime is recreated.
    std::atomic<bool> mBufferError{false};
};

OSStatus ProcessCoreAudio(AudioDeviceID device, const AudioTimeStamp *now,
                          const AudioBufferList *input, const AudioTimeStamp *inputTime,
                          AudioBufferList *output, const AudioTimeStamp *outputTime,
                          void *context) EAR_TUNER_NONBLOCKING;
