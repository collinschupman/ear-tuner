#pragma once

#include "dsp/multi_band_splitter.h"
#include "dsp/multi_band_wide_dynamic_range_compressor.h"
#include "dsp/one_pole_low_pass.h"
#include "dsp/peak_limiter.h"
#include "dsp/stereo_frame.h"
#include "dsp/wide_dynamic_range_compressor.h"
#include "ear_tuner/focus_types.h"

#include <algorithm>

/**
 * Processes stereo samples with independent focus settings for each channel.
 *
 * Focus compression, smoothed output gain, and per-ear limiting run before a
 * smoothed wet/dry mix. Configure this processor and process samples on the audio
 * thread; its DSP state is mutable and is not internally synchronized.
 */
class EarTunerProcessor {
   public:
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
            mSampleRate = sampleRate;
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
        // Reject non-finite samples before they enter the stateful crossovers or dry path.
        const StereoFrame dry = input.Sanitized();
        mOutputGain = Ramp(mOutputGain, mTargetOutputGain);
        mStereoLink = Ramp(mStereoLink, mTargetStereoLink);
        mComfort = Ramp(mComfort, mTargetComfort);
        auto wet = Compressor::ProcessStereo(mLeftCompressor, mRightCompressor, dry, mStereoLink);
        wet.SetChannels(wet.Left() * mOutputGain, wet.Right() * mOutputGain);
        const float ceiling =
            PeakLimiter::Ceiling() + mComfort * (kComfortCeiling - PeakLimiter::Ceiling());
        wet = PeakLimiter::ProcessStereo(mLeftOutputLimiter, mRightOutputLimiter, wet, mStereoLink,
                                         ceiling);
        input.SetChannels(Mix(dry.Left() * mOutputGain, wet.Left(), mLeftMode, mLeftWetMix),
                          Mix(dry.Right() * mOutputGain, wet.Right(), mRightMode, mRightWetMix));
    }

   private:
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
    float mStereoLink = 0.0f;
    float mTargetStereoLink = 0.0f;
    float mComfort = 0.0f;
    float mTargetComfort = 0.0f;
    bool mInitialized = false;
    Compressor mLeftCompressor;
    Compressor mRightCompressor;
    PeakLimiter mLeftOutputLimiter;
    PeakLimiter mRightOutputLimiter;
};