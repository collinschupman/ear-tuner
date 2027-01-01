#pragma once

#include "dsp/multi_band_splitter.h"
#include "dsp/multi_band_wide_dynamic_range_compressor.h"
#include "dsp/one_pole_low_pass.h"
#include "dsp/wide_dynamic_range_compressor.h"

#include <algorithm>
#include <cmath>

class BilinearLowPass {
   public:
    explicit BilinearLowPass(float cutoff)
        : mCutoff(cutoff)
    {
    }

    void SetSampleRate(float rate) noexcept
    {
        const double k = std::tan(3.141592653589793 * mCutoff / rate);
        mCoefficient = static_cast<float>(k / (1 + k));
    }

    float Process(float input) noexcept
    {
        const float delta = mCoefficient * (input - mState);
        const float output = mState + delta;
        mState = output + delta;
        return output;
    }

   private:
    float mCutoff;
    float mCoefficient = 0;
    float mState = 0;
};

// Keep both detector histories warm. Blend before the shared output gain and limiter.
class FilterComparison {
   public:
    void SetSampleRate(float rate) noexcept
    {
        mCurrent.SetSampleRate(rate);
        mBilinear.SetSampleRate(rate);
        mStep = 1.0f / (0.02f * rate);
    }

    void SetParameters(const std::array<float, 4> &gains, float threshold) noexcept
    {
        mCurrent.SetParameters(gains, threshold);
        mBilinear.SetParameters(gains, threshold);
    }

    void Select(bool bilinear) noexcept { mSelected = bilinear; }

    float Process(float input) noexcept
    {
        const float a = mCurrent.Process(input);
        const float b = mBilinear.Process(input);
        mMix = std::clamp(mMix + (mSelected ? mStep : -mStep), 0.0f, 1.0f);
        if (mMix == 0) {
            return a;
        }
        if (mMix == 1) {
            return b;
        }
        return a + (b - a) * mMix;
    }

   private:
    template <typename Filter>
    using Path =
        FourBandWideDynamicRangeCompressor<FourBandSplitter<Filter>, WideDynamicRangeCompressor>;
    Path<OnePoleLowPass> mCurrent;
    Path<BilinearLowPass> mBilinear;
    float mStep = 0;
    float mMix = 0;
    bool mSelected = false;
};
