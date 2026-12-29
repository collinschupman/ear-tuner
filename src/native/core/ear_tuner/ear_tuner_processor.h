#pragma once

#include "dsp/multi_band_splitter.h"
#include "dsp/multi_band_wide_dynamic_range_compressor.h"
#include "dsp/one_pole_low_pass.h"
#include "dsp/peak_limiter.h"
#include "dsp/stereo_frame.h"
#include "dsp/wide_dynamic_range_compressor.h"
#include "ear_tuner/control_state.h"

#include <algorithm>

#if defined(EAR_TUNER_ENABLE_SPATIAL_LIMITER)
#include "dsp/true_peak_limiter.h"

#include <optional>
#endif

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

#if defined(EAR_TUNER_ENABLE_SPATIAL_LIMITER)
    static constexpr size_t kPlaybackDelay = EAR_TUNER_SPATIAL_DELAY_FRAMES;
#else
    static constexpr size_t kPlaybackDelay = 0;
#endif

    // Called before streaming. Lab references retain the zero-delay sample limiter.
    static EarTunerProcessor ForPlayback(EarTunerControlState &control,
                                         BlockMode mode = BlockMode::Default)
    {
        EarTunerProcessor processor(mode);
#if defined(EAR_TUNER_ENABLE_SPATIAL_LIMITER)
        control.mStereoLink.store(0.8f);
        processor.mLookahead.emplace();
#else
        (void)control;
#endif
        return processor;
    }

    void ClearLookahead() noexcept
    {
#if defined(EAR_TUNER_ENABLE_SPATIAL_LIMITER)
        if (mLookahead && mSampleRate > 0.0f && std::isfinite(mSampleRate)) {
            mLookahead->Reset(mSampleRate);
        }
#endif
    }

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
     * @param tuning Band gains, compression threshold and optional dynamics controls.
     * @param outputGain Linear output gain, clamped to [0, 1.5].
     */
    void Configure(FocusMode leftMode, uint8_t leftLevel, FocusMode rightMode, uint8_t rightLevel,
                   float sampleRate, const DspTuning &tuning = {}, float outputGain = 1.0f)
    {
        const float comfort = std::clamp(tuning.mComfort, 0.0f, 1.0f);
        if (sampleRate != mSampleRate || comfort != mTargetComfort) {
            const float releaseSpeed = 1.0f + 3.0f * comfort;
            mLeftCompressor.SetSampleRate(sampleRate, releaseSpeed);
            mRightCompressor.SetSampleRate(sampleRate, releaseSpeed);
            mLeftOutputLimiter.SetSampleRate(sampleRate, releaseSpeed, comfort);
            mRightOutputLimiter.SetSampleRate(sampleRate, releaseSpeed, comfort);
            mTargetComfort = comfort;
            if (sampleRate != mSampleRate) {
                mSampleRate = sampleRate;
                ClearLookahead();
            }
            mTransitionRate = 1.0f / (sampleRate * kTransitionSeconds);
        }
        mTargetOutputGain = std::clamp(outputGain, 0.0f, kMaximumOutputGain);
        const bool matching =
            leftMode != FocusMode::Off && leftMode == rightMode && leftLevel == rightLevel;
        mTargetStereoLink = matching ? std::clamp(tuning.mStereoLink, 0.0f, 1.0f) : 0.0f;
        if (!mInitialized) {
            mOutputGain = mTargetOutputGain;
            mStereoLink = mTargetStereoLink;
            mComfort = mTargetComfort;
            mInitialized = true;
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
        ProcessFrame(input, [this](StereoFrame dry, float link) {
            return Compressor::ProcessStereo(mLeftCompressor, mRightCompressor, dry, link);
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
    // Select once at construction, never query the CPU in the sample loop.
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
        const StereoFrame dry = input.Sanitized();
        mOutputGain = Ramp(mOutputGain, mTargetOutputGain);
        mStereoLink = Ramp(mStereoLink, mTargetStereoLink);
        mComfort = Ramp(mComfort, mTargetComfort);
        auto wet = compress(dry, mStereoLink);
        wet.SetChannels(wet.Left() * mOutputGain, wet.Right() * mOutputGain);
        const float ceiling =
            PeakLimiter::Ceiling() + mComfort * (kComfortCeiling - PeakLimiter::Ceiling());
        mLeftWetMix = Ramp(mLeftWetMix, SelectFocusOutput(mLeftMode, 0.0f, mTargetWetMix));
        mRightWetMix = Ramp(mRightWetMix, SelectFocusOutput(mRightMode, 0.0f, mTargetWetMix));
        const auto original =
            StereoFrame::FromChannels(dry.Left() * mOutputGain, dry.Right() * mOutputGain);
#if defined(EAR_TUNER_ENABLE_SPATIAL_LIMITER)
        if (mLookahead) {
            input = mLookahead->Process(original, wet.Sanitized(), mLeftWetMix, mRightWetMix,
                                        mStereoLink, ceiling);
            return;
        }
#endif
        wet = PeakLimiter::ProcessStereo(mLeftOutputLimiter, mRightOutputLimiter, wet, mStereoLink,
                                         ceiling);
        input.SetChannels(Mix(original.Left(), wet.Left(), mLeftWetMix),
                          Mix(original.Right(), wet.Right(), mRightWetMix));
    }

    static constexpr float kTransitionSeconds = 0.02f;
    static constexpr float kMaximumOutputGain = 1.5f;
    static constexpr float kComfortCeiling = 0.5f;

    using Compressor = FourBandWideDynamicRangeCompressor<FourBandSplitter<OnePoleLowPass>,
                                                          WideDynamicRangeCompressor>;

    void ConfigureFocus(Compressor &compressor, FocusMode mode, uint8_t level,
                        const DspTuning &tuning) const
    {
        // Keep the last wet curve running while this ear fades to dry.
        if (mode != FocusMode::Off) {
            const auto gains = FocusCompressionGains(mode, level, tuning);
            const float knee = EffectiveCompressionThreshold(gains, tuning.mCompressionThreshold);
            // Full comfort starts compression 12 dB earlier without changing the quiet boost.
            compressor.SetParameters(gains, knee * (1.0f - 0.75f * mTargetComfort));
        }
    }

    float Ramp(float current, float target) const
    {
        if (current == target) {
            return current;
        }
        if (current < target) {
            return std::min(target, current + mTransitionRate);
        }
        return std::max(target, current - mTransitionRate);
    }

    static float Mix(float dry, float wet, float mix)
    {
        if (mix == 0.0f) {
            return dry;
        }
        return mix == 1.0f ? wet : dry + (wet - dry) * mix;
    }

#if defined(EAR_TUNER_ENABLE_SPATIAL_LIMITER)
    struct Lookahead {
        // Delay the mix and link with the audio so control changes stay sample-aligned.
        struct Frame {
            StereoFrame dry, wet;
            float leftMix, rightMix, link, ceiling;
        };
        std::array<Frame, kPlaybackDelay> mFrames{};
        size_t mNext = 0;
        TruePeakLimiter<kPlaybackDelay> mLeft{48000.0f, true}, mRight{48000.0f, true};

        void Reset(float rate) noexcept
        {
            mFrames = {};
            mNext = 0;
            mLeft.Reset(rate, true);
            mRight.Reset(rate, true);
        }

        StereoFrame Process(StereoFrame dry, StereoFrame wet, float leftMix, float rightMix,
                            float link, float ceiling) noexcept
        {
            // Scale only the detector, preserving the comfort ceiling and the dry signal.
            const float scale = PeakLimiter::Ceiling() / ceiling;
            const float left = mLeft.UpdateGain(wet.Left() * scale);
            const float right = mRight.UpdateGain(wet.Right() * scale);
            auto out = mFrames[mNext];
            mFrames[mNext] = {dry, wet, leftMix, rightMix, link, ceiling};
            mNext = (mNext + 1) % kPlaybackDelay;
            out.wet.ApplyLinkedGains(left, right, out.link);
            const float l = std::clamp(out.wet.Left(), -out.ceiling, out.ceiling);
            const float r = std::clamp(out.wet.Right(), -out.ceiling, out.ceiling);
            return StereoFrame::FromChannels(Mix(out.dry.Left(), l, out.leftMix),
                                             Mix(out.dry.Right(), r, out.rightMix));
        }
    };
    std::optional<Lookahead> mLookahead;
#endif

    FocusMode mLeftMode = FocusMode::Off;
    FocusMode mRightMode = FocusMode::Off;
    float mSampleRate = 0.0f;
    float mLeftWetMix = 0.0f;
    float mRightWetMix = 0.0f;
    float mTargetWetMix = 0.0f;
    float mTransitionRate = 0.0f;
    float mOutputGain = 1.0f;
    float mTargetOutputGain = 1.0f;
    float mStereoLink = 0.0f;
    float mTargetStereoLink = 0.0f;
    float mComfort = 0.0f;
    float mTargetComfort = 0.0f;
    bool mInitialized = false;
    bool mUseSimd = SimdAvailable();
    Compressor mLeftCompressor;
    Compressor mRightCompressor;
    PeakLimiter mLeftOutputLimiter;
    PeakLimiter mRightOutputLimiter;
};