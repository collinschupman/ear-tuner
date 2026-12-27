#pragma once

#include "dsp/multi_band_splitter.h"
#include "dsp/multi_band_wide_dynamic_range_compressor.h"
#include "dsp/one_pole_low_pass.h"
#include "dsp/wide_dynamic_range_compressor.h"

#include <array>
#include <cstddef>

#if defined(__AVX2__)
#include <immintrin.h>
#elif defined(_M_ARM64)
#include <arm64_neon.h>
#elif defined(__aarch64__)
#include <arm_neon.h>
#else
#error "The SIMD compressor requires an ARM64 or AVX2 translation unit"
#endif

// Pack the independent detectors once per block. The scalar compressors remain
// the source of coefficients and retain their histories between blocks.
class SimdFourBandCompressor {
    using Channel = FourBandWideDynamicRangeCompressor<FourBandSplitter<OnePoleLowPass>,
                                                       WideDynamicRangeCompressor>;
    using Bands = std::array<float, 4>;

   public:
    SimdFourBandCompressor(Channel &left, Channel &right) noexcept
        : mLeft(left)
        , mRight(right)
    {
        for (size_t i = 0; i < 8; ++i) {
            const auto &band = Band(i);
            mEnvelope[i] = band.mEnvelope;
            mGain[i] = band.mGain;
            mMaxGain[i] = band.mMaxGain;
            mThreshold[i] = band.mThreshold;
            // Preserve the scalar rate interpolation's rounding when the attack mask is one.
            mAttack[i] = band.mReleaseRate + (band.mAttackRate - band.mReleaseRate);
            mRelease[i] = band.mReleaseRate;
        }
    }

    ~SimdFourBandCompressor()
    {
        for (size_t i = 0; i < 8; ++i) {
            auto &band = Band(i);
            band.mEnvelope = mEnvelope[i];
            band.mGain = mGain[i];
        }
    }

    SimdFourBandCompressor(const SimdFourBandCompressor &) = delete;
    SimdFourBandCompressor &operator=(const SimdFourBandCompressor &) = delete;

    StereoFrame Process(StereoFrame input, float link) noexcept
    {
        auto left = mLeft.mSplitter.Process(input.Left());
        auto right = mRight.mSplitter.Process(input.Right());
#if defined(__AVX2__)
        const auto samples = _mm256_set_m128(_mm_loadu_ps(right.data()), _mm_loadu_ps(left.data()));
        auto gain = UpdateGain(samples);
        if (link > 0.0f) {
            const auto other =
                _mm256_permutevar8x32_ps(gain, _mm256_setr_epi32(4, 5, 6, 7, 0, 1, 2, 3));
            gain = Mix(_mm256_min_ps(gain, other), gain, _mm256_set1_ps(1.0f - link));
        }
        const auto output = _mm256_mul_ps(samples, gain);
        _mm_storeu_ps(left.data(), _mm256_castps256_ps128(output));
        _mm_storeu_ps(right.data(), _mm256_extractf128_ps(output, 1));
#else
        const auto l = vld1q_f32(left.data());
        const auto r = vld1q_f32(right.data());
        auto gainL = UpdateGain(l, 0);
        auto gainR = UpdateGain(r, 4);
        if (link > 0.0f) {
            const auto common = vminq_f32(gainL, gainR);
            const auto independent = vdupq_n_f32(1.0f - link);
            gainL = Mix(common, gainL, independent);
            gainR = Mix(common, gainR, independent);
        }
        vst1q_f32(left.data(), vmulq_f32(l, gainL));
        vst1q_f32(right.data(), vmulq_f32(r, gainR));
#endif
        return StereoFrame::FromChannels(Sum(left), Sum(right));
    }

   private:
    WideDynamicRangeCompressor &Band(size_t i) noexcept
    {
        return i < 4 ? mLeft.mCompressors[i] : mRight.mCompressors[i - 4];
    }

    static float Sum(const Bands &bands) noexcept
    {
        return bands[0] + bands[1] + bands[2] + bands[3];
    }

#if defined(__AVX2__)
    static __m256 Mix(__m256 a, __m256 b, __m256 amount) noexcept
    {
        return _mm256_add_ps(a, _mm256_mul_ps(_mm256_sub_ps(b, a), amount));
    }

    __m256 UpdateGain(__m256 input) noexcept
    {
        const auto one = _mm256_set1_ps(1.0f);
        const auto magnitude = _mm256_andnot_ps(_mm256_set1_ps(-0.0f), input);
        const auto attack = _mm256_loadu_ps(mAttack.data());
        const auto release = _mm256_loadu_ps(mRelease.data());
        auto envelope = _mm256_loadu_ps(mEnvelope.data());
        const auto rising = _mm256_cmp_ps(magnitude, envelope, _CMP_GT_OQ);
        envelope = Mix(envelope, magnitude, _mm256_blendv_ps(release, attack, rising));
        _mm256_storeu_ps(mEnvelope.data(), envelope);

        const auto threshold = _mm256_loadu_ps(mThreshold.data());
        const auto maxGain = _mm256_loadu_ps(mMaxGain.data());
        const auto ratio = _mm256_div_ps(threshold, _mm256_max_ps(envelope, threshold));
        const auto compressed = _mm256_max_ps(one, _mm256_mul_ps(maxGain, _mm256_sqrt_ps(ratio)));
        const auto enabled = _mm256_and_ps(one, _mm256_cmp_ps(maxGain, one, _CMP_GT_OQ));
        const auto target = Mix(maxGain, compressed, enabled);
        auto gain = _mm256_loadu_ps(mGain.data());
        const auto falling = _mm256_cmp_ps(target, gain, _CMP_LT_OQ);
        gain = Mix(gain, target, _mm256_blendv_ps(release, attack, falling));
        _mm256_storeu_ps(mGain.data(), gain);
        return gain;
    }
#else
    static float32x4_t Mix(float32x4_t a, float32x4_t b, float32x4_t amount) noexcept
    {
        return vfmaq_f32(a, vsubq_f32(b, a), amount);
    }

    float32x4_t UpdateGain(float32x4_t input, size_t offset) noexcept
    {
        const auto one = vdupq_n_f32(1.0f);
        const auto magnitude = vabsq_f32(input);
        const auto attack = vld1q_f32(mAttack.data() + offset);
        const auto release = vld1q_f32(mRelease.data() + offset);
        auto envelope = vld1q_f32(mEnvelope.data() + offset);
        const auto rising = vcgtq_f32(magnitude, envelope);
        envelope = Mix(envelope, magnitude, vbslq_f32(rising, attack, release));
        vst1q_f32(mEnvelope.data() + offset, envelope);

        const auto threshold = vld1q_f32(mThreshold.data() + offset);
        const auto maxGain = vld1q_f32(mMaxGain.data() + offset);
        const auto ratio = vdivq_f32(threshold, vmaxq_f32(envelope, threshold));
        const auto compressed = vmaxq_f32(one, vmulq_f32(maxGain, vsqrtq_f32(ratio)));
        const auto enabled = vbslq_f32(vcgtq_f32(maxGain, one), one, vdupq_n_f32(0.0f));
        const auto target = Mix(maxGain, compressed, enabled);
        auto gain = vld1q_f32(mGain.data() + offset);
        gain = Mix(gain, target, vbslq_f32(vcltq_f32(target, gain), attack, release));
        vst1q_f32(mGain.data() + offset, gain);
        return gain;
    }
#endif

    Channel &mLeft;
    Channel &mRight;
    std::array<float, 8> mEnvelope, mGain, mMaxGain, mThreshold, mAttack, mRelease;
};
