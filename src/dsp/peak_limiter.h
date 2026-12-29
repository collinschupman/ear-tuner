#pragma once

#include "dsp/stereo_frame.h"

#include <algorithm>
#include <cmath>

/**
 * Stateful peak limiter that caps finite samples at a sample-peak ceiling.
 *
 * Gain reduction is applied immediately; gain then recovers toward unity.
 * Non-finite input samples are replaced with silence.
 */
class PeakLimiter {
   public:
    /**
     * Sets the sample rate used to calculate the gain-release step.
     *
     * Invalid sample rates are ignored, leaving the previous release rate.
     *
     * @param sampleRate Audio sample rate in samples per second.
     * @param releaseSpeed Multiplier on the default release rate.
     * @param smoothing Additional release stage as a fraction of the release time.
     */
    void SetSampleRate(float sampleRate, float releaseSpeed = 1.0f, float smoothing = 0.0f) noexcept
    {
        if (sampleRate <= 0.0f || !std::isfinite(sampleRate) || releaseSpeed <= 0.0f ||
            !std::isfinite(releaseSpeed) || !std::isfinite(smoothing)) {
            return;
        }
        const float releaseSamples = sampleRate * kReleaseSeconds / releaseSpeed;
        mReleaseRate = 1.0f / releaseSamples;
        mSmoothingRate = 1.0f / std::max(1.0f, releaseSamples * smoothing);
    }

    /**
     * Limits one input sample and updates the limiter's gain state.
     *
     * @param input Input sample; NaN and infinity are treated as zero.
     * @return Output sample whose magnitude does not exceed Ceiling().
     */
    float Process(float input) noexcept
    {
        input = std::isfinite(input) ? input : 0.0f;
        return std::clamp(input * UpdateGain(input, kCeiling), -kCeiling, kCeiling);
    }

    /** Limit both channels, optionally sharing attenuation during attack and recovery. */
    static StereoFrame ProcessStereo(PeakLimiter &left, PeakLimiter &right, StereoFrame input,
                                     float link, float ceiling) noexcept
    {
        return ProcessStereoWithGains(
            left, right, input, ceiling,
            [link](StereoFrame &pair, float l, float r) { pair.ApplyLinkedGains(l, r, link); });
    }

    /** Apply the gain policy before the final sample clamp, including on zero crossings. */
    template <typename ApplyGains>
    static StereoFrame ProcessStereoWithGains(PeakLimiter &left, PeakLimiter &right,
                                              StereoFrame input, float ceiling,
                                              ApplyGains apply) noexcept
    {
        input = input.Sanitized();
        apply(input, left.UpdateGain(input.Left(), ceiling),
              right.UpdateGain(input.Right(), ceiling));
        return StereoFrame::FromChannels(std::clamp(input.Left(), -ceiling, ceiling),
                                         std::clamp(input.Right(), -ceiling, ceiling));
    }

    /** Returns the default maximum output magnitude as a linear amplitude. */
    static constexpr float Ceiling() { return kCeiling; }

   private:
    float UpdateGain(float input, float ceiling) noexcept
    {
        const float magnitude = std::abs(input);
        float targetGain = ceiling / std::max(magnitude, ceiling);
        // Slow the start of a fast release between bass peaks, never the attack.
        if (mSmoothingRate < 1.0f) {
            targetGain = std::min(
                targetGain, mSmoothedTarget + (targetGain - mSmoothedTarget) * mSmoothingRate);
        }
        mSmoothedTarget = targetGain;
        const float releasedGain = mGain + (targetGain - mGain) * mReleaseRate;
        mGain = std::min(targetGain, releasedGain);
        return mGain;
    }

    static constexpr float kCeiling = 0.89125094f;
    static constexpr float kReleaseSeconds = 0.1f;

    float mGain = 1.0f;
    float mReleaseRate = 0.0f;
    float mSmoothedTarget = 1.0f;
    float mSmoothingRate = 1.0f;
};