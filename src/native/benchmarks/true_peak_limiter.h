#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>

// Lab only: 32 samples of interpolation delay and 32 more of gain lookahead.
class TruePeakLimiter {
   public:
    TruePeakLimiter(float rate, bool adaptive)
        : mRelease(1.0f / (rate * (adaptive ? 0.025f : 0.1f)))
        , mBuild(adaptive ? 1.0f / (rate * 0.25f) : 0.0f)
        , mSlowRelease(1.0f / (rate * 0.1f))
        , mHoldSamples(adaptive ? static_cast<size_t>(rate * 0.008f) : 0)
    {
        // Blackman-windowed sinc for the three missing quarter-sample phases.
        constexpr double pi = 3.14159265358979323846;
        for (size_t p = 0; p < mPhases.size(); ++p) {
            double sum = 0;
            for (size_t i = 0; i < kTaps; ++i) {
                const double x =
                    static_cast<double>(i) - (kDelay / 2 - 1) - 0.25 * static_cast<double>(p + 1);
                const double angle = pi * x / (kDelay / 2);
                const double window = 0.42 + 0.5 * std::cos(angle) + 0.08 * std::cos(2 * angle);
                const double tap = window * std::sin(pi * x) / (pi * x);
                mPhases[p][i] = static_cast<float>(tap);
                sum += tap;
            }
            float norm = 0;
            for (auto &tap : mPhases[p]) {
                tap /= static_cast<float>(sum);
                norm += std::abs(tap);
            }
            mQuiet = std::min(mQuiet, 0.99f * kCeiling / norm);
        }
    }

    float Process(float input) noexcept
    {
        const float delayed = mSamples[mNext];
        mSamples[mNext] = input;
        const float expired = mHistory[mNext];
        const float required = mHistory[mNext] = RequiredReduction(input);
        if (required >= mHeld) {
            mHeld = required;
        } else if (expired == mHeld) {
            mHeld = *std::max_element(mHistory.begin(), mHistory.end());
        }

        // Bridge successive bass peaks before allowing the faster release.
        if (mHeld >= mFast) {
            mFast = mHeld;
            mHold = mHoldSamples;
        } else if (mHold > 0) {
            --mHold;
        } else {
            mFast = std::max(mHeld, mFast - mFast * mRelease);
        }
        if (mFast > mSlow) {
            mSlow += (mFast - mSlow) * mBuild;
        } else {
            mSlow -= mSlow * mSlowRelease;
        }
        const float reduction = std::max(mFast, mSlow);
        auto &old = mRamp[mNext % mRamp.size()];
        mSum += static_cast<double>(reduction) - old;
        old = reduction;
        mNext = (mNext + 1) % kDelay;
        return delayed * (1.0f - static_cast<float>(mSum / kRamp));
    }

   private:
    static constexpr size_t kDelay = 64;
    static constexpr size_t kTaps = kDelay;
    static constexpr size_t kRamp = 16;
    static constexpr float kCeiling = 0.84139514f;  // -1.5 dB, including 0.5 dB margin.

    float RequiredReduction(float input) noexcept
    {
        // Skip the FIR only when max(|x|) * sum(|taps|) bounds every phase below ceiling.
        if (std::abs(input) >= mQuiet) {
            mPending = kTaps;
        }
        if (!mPending) {
            return 0;
        }
        --mPending;
        float peak = std::abs(mSamples[(mNext + kDelay / 2) % kDelay]);
        for (const auto &phase : mPhases) {
            float sample = 0;
            for (size_t i = 0; i < kTaps; ++i) {
                sample += phase[i] * mSamples[(mNext + 1 + i) % kDelay];
            }
            peak = std::max(peak, std::abs(sample));
        }
        return 1.0f - kCeiling / std::max(peak, kCeiling);
    }

    std::array<std::array<float, kTaps>, 3> mPhases{};
    std::array<float, kDelay> mSamples{}, mHistory{};
    std::array<float, kRamp> mRamp{};
    size_t mNext = 0, mPending = 0, mHold = 0;
    double mSum = 0;
    float mFast = 0, mSlow = 0, mQuiet = kCeiling, mHeld = 0;
    float mRelease, mBuild, mSlowRelease;
    size_t mHoldSamples;
};
