#pragma once

#include "dsp/multi_band_splitter.h"
#include "dsp/multi_band_wide_dynamic_range_compressor.h"
#include "dsp/one_pole_low_pass.h"
#include "dsp/peak_limiter.h"
#include "dsp/stereo_frame.h"
#include "dsp/wide_dynamic_range_compressor.h"
#include "ear_tuner/focus_types.h"
#ifdef EAR_TUNER_MAC_FILTER_TEST
#include "platform/macos/filter_comparison.h"
#endif

#include <algorithm>
#include <cmath>

#if defined(EAR_TUNER_ENABLE_SIMD) && defined(_MSC_VER) && defined(_M_X64)
#include <intrin.h>
#endif

struct PlanarStereoBlock {
    const float *inputLeft;
    const float *inputRight;
    float *outputLeft;
    float *outputRight;
    uint32_t frames;

    template <typename ProcessFrame>
    void Process(ProcessFrame process) const
    {
        const float silence = 0.0f;
        const float *left = inputLeft ? inputLeft : &silence;
        const float *right = inputRight ? inputRight : &silence;
        for (uint32_t i = 0; i < frames; ++i) {
            auto frame = StereoFrame::FromChannels(*left, *right);
            process(frame);
            outputLeft[i] = frame.Left();
            outputRight[i] = frame.Right();
            left += inputLeft ? 1 : 0;
            right += inputRight ? 1 : 0;
        }
    }
};

/**
 * Processes stereo samples with independent focus settings for each channel.
 *
 * Focus compression, smoothed output gain, and per-ear limiting run before a
 * smoothed wet/dry mix. Configure this processor and process samples on the audio
 * thread; its DSP state is mutable and is not internally synchronized.
 */
class EarTunerProcessor {
   public:
    enum class BlockMode { Default, Scalar };

    EarTunerProcessor() = default;
    explicit EarTunerProcessor(BlockMode mode)
        : mUseSimd(mode == BlockMode::Default && SimdAvailable())
    {
    }

    bool UsesSimd() const noexcept { return mUseSimd; }
#ifdef EAR_TUNER_MAC_FILTER_TEST
    void SelectBilinear(bool selected) noexcept
    {
        mLeftCompressor.Select(selected);
        mRightCompressor.Select(selected);
    }
#endif

    /**
     * Configures per-channel focus processing and output gain.
     *
     * The sample rate is forwarded to the compressors and limiters whenever it
     * changes. Focus and output-gain changes are ramped during Process().
     *
     * @param leftMode Focus mode for the left channel.
     * @param leftLevel Focus strength for the left channel; levels are clamped
     *                  by FocusCompressionGains.
     * @param rightMode Focus mode for the right channel.
     * @param rightLevel Focus strength for the right channel.
     * @param sampleRate Audio sample rate in samples per second.
     * @param tuning Frequency-band gains and compression threshold.
     * @param outputGain Linear output gain, clamped to [0, 1.5].
     */
    void Configure(FocusMode leftMode, uint8_t leftLevel, FocusMode rightMode, uint8_t rightLevel,
                   float sampleRate, const DspTuning &tuning = {}, float outputGain = 1.0f)
    {
        if (sampleRate != mSampleRate) {
            mLeftCompressor.SetSampleRate(sampleRate);
            mRightCompressor.SetSampleRate(sampleRate);
            mLeftOutputLimiter.SetSampleRate(sampleRate);
            mRightOutputLimiter.SetSampleRate(sampleRate);
            mSampleRate = sampleRate;
            mTransitionRate = 1.0f / (sampleRate * kTransitionSeconds);
        }
        mTargetOutputGain = std::clamp(outputGain, 0.0f, kMaximumOutputGain);
        if (!mGainInitialized) {
            mOutputGain = mTargetOutputGain;
            mGainInitialized = true;
        }
        mLeftMode = leftMode;
        mRightMode = rightMode;
        SetFocusEnabled(leftMode != FocusMode::Off || rightMode != FocusMode::Off);
        ConfigureFocus(mLeftCompressor, leftMode, leftLevel, tuning);
        ConfigureFocus(mRightCompressor, rightMode, rightLevel, tuning);
    }

    /**
     * Sets the target wet/dry mix for focus processing.
     *
     * The transition is smoothed over approximately 20 ms by Process().
     *
     * @param enabled True to enable processed audio; false to select dry audio.
     */
    void SetFocusEnabled(bool enabled) { mTargetWetMix = enabled ? 1.0f : 0.0f; }

    /**
     * Processes one stereo frame in place.
     *
     * Output gain is smoothed and applied before limiting focused channels.
     * Each ear fades independently to its gain-adjusted original signal when
     * switched off. A non-finite sample is treated as silence for that ear.
     *
     * @param input Frame to process; replaced with the output samples.
     */
    void Process(StereoFrame &input)
    {
        ProcessFrame(input, [this](StereoFrame dry) {
            return StereoFrame::FromChannels(mLeftCompressor.Process(dry.Left()),
                                             mRightCompressor.Process(dry.Right()));
        });
    }

    void ProcessBlock(const PlanarStereoBlock &block)
    {
#if defined(EAR_TUNER_ENABLE_SIMD)
        if (mUseSimd && block.frames != 0) {
            ProcessSimdBlock(block);
            return;
        }
#endif
        block.Process([this](StereoFrame &frame) { Process(frame); });
    }

   private:
    static bool SimdAvailable() noexcept
    {
#if !defined(EAR_TUNER_ENABLE_SIMD)
        return false;
#elif defined(__aarch64__) || defined(_M_ARM64)
        return true;
#elif defined(_MSC_VER) && defined(_M_X64)
        int info[4];
        __cpuid(info, 0);
        if (info[0] < 7) {
            return false;
        }
        __cpuid(info, 1);
        constexpr int avxAndOsXsave = (1 << 28) | (1 << 27);
        if ((info[2] & avxAndOsXsave) != avxAndOsXsave || (_xgetbv(0) & 6) != 6) {
            return false;
        }
        __cpuidex(info, 7, 0);
        return (info[1] & (1 << 5)) != 0;
#elif defined(__x86_64__)
        return __builtin_cpu_supports("avx2");
#else
        return false;
#endif
    }

#if defined(EAR_TUNER_ENABLE_SIMD)
    void ProcessSimdBlock(const PlanarStereoBlock &block);
#endif

    template <typename Compress>
    void ProcessFrame(StereoFrame &input, Compress &&compress)
    {
        // Reject non-finite samples before they enter the stateful crossovers or dry path.
        const float left = std::isfinite(input.Left()) ? input.Left() : 0.0f;
        const float right = std::isfinite(input.Right()) ? input.Right() : 0.0f;
        mOutputGain = Ramp(mOutputGain, mTargetOutputGain);
        const auto wet = compress(StereoFrame::FromChannels(left, right));
        const float wetLeft = mLeftOutputLimiter.Process(wet.Left() * mOutputGain);
        const float wetRight = mRightOutputLimiter.Process(wet.Right() * mOutputGain);
        input.SetChannels(Mix(left * mOutputGain, wetLeft, mLeftMode, mLeftWetMix),
                          Mix(right * mOutputGain, wetRight, mRightMode, mRightWetMix));
    }

    static constexpr float kTransitionSeconds = 0.02f;
    static constexpr float kMaximumOutputGain = 1.5f;

#ifdef EAR_TUNER_MAC_FILTER_TEST
    using Compressor = FilterComparison;
#else
    using Compressor = FourBandWideDynamicRangeCompressor<FourBandSplitter<OnePoleLowPass>,
                                                          WideDynamicRangeCompressor>;
#endif

    static void ConfigureFocus(Compressor &compressor, FocusMode mode, uint8_t level,
                               const DspTuning &tuning)
    {
        // Keep the last wet curve running while this ear fades to dry.
        if (mode != FocusMode::Off) {
            const auto gains = FocusCompressionGains(mode, level, tuning);
            compressor.SetParameters(
                gains, EffectiveCompressionThreshold(gains, tuning.mCompressionThreshold));
        }
    }

    float Ramp(float current, float target) const
    {
        if (current < target) {
            return std::min(target, current + mTransitionRate);
        }
        return std::max(target, current - mTransitionRate);
    }

    float Mix(float dry, float wet, FocusMode mode, float &mix) const
    {
        mix = Ramp(mix, SelectFocusOutput(mode, 0.0f, mTargetWetMix));
        if (mix == 0.0f) {
            return dry;
        }
        return mix == 1.0f ? wet : dry + (wet - dry) * mix;
    }

    FocusMode mLeftMode = FocusMode::Off;
    FocusMode mRightMode = FocusMode::Off;
    float mSampleRate = 0.0f;
    float mLeftWetMix = 0.0f;
    float mRightWetMix = 0.0f;
    float mTargetWetMix = 0.0f;
    float mTransitionRate = 0.0f;
    float mOutputGain = 1.0f;
    float mTargetOutputGain = 1.0f;
    bool mGainInitialized = false;
    bool mUseSimd = SimdAvailable();
    Compressor mLeftCompressor;
    Compressor mRightCompressor;
    PeakLimiter mLeftOutputLimiter;
    PeakLimiter mRightOutputLimiter;
};