#pragma once

#include "dsp/multi_band_splitter.h"
#include "dsp/one_pole_low_pass.h"

#include <algorithm>
#include <array>
#include <cmath>

// Offline speech-presence experiment. Each decision uses a completed 20 ms
// frame and earlier state, never later samples or the isolated speech stem.
class SpeechFeatures {
   public:
    static constexpr size_t kRate = 16000;
    static constexpr size_t kFrames = 50;
    static constexpr size_t kSamples = kRate / kFrames;
    using Features = std::array<float, 13>;
    using Row = std::array<float, Features{}.size() + 1>;
    static constexpr std::array<size_t, 3> kLags{0, 2, 6};
    static constexpr size_t kHidden = 16;
    using Weights = std::array<float, kHidden *(kLags.size() * Features{}.size() + 2) + 1>;

    SpeechFeatures() { mBands.SetSampleRate(kRate); }

    Features Process(const float *input) noexcept
    {
        std::array<float, 7> power{};
        float energy = 0.0f;
        float peak = 0.0f;
        int crossings = 0;
        for (size_t i = 0; i < kSamples; ++i) {
            const auto bands = mBands.Process(input[i]);
            for (size_t b = 0; b < power.size(); ++b) {
                power[b] += bands[b] * bands[b];
            }
            energy += input[i] * input[i];
            peak = std::max(peak, std::abs(input[i]));
            crossings += i > 0 && (input[i] < 0) != (input[i - 1] < 0);
        }
        float total = 1e-12f;
        for (float value : power) {
            total += value;
        }
        Features features{};
        features[0] = (power[2] + power[3] + power[4] + power[5]) / total;
        for (size_t b = 0; b < power.size(); ++b) {
            const float fraction = power[b] / total;
            features[b + 1] = std::log(fraction + 1e-6f);
            features[8] += std::abs(fraction - mPrevious[b]);
            mPrevious[b] = fraction;
        }
        features[9] = static_cast<float>(crossings) / (kSamples - 1);
        features[10] = peak / std::sqrt(energy / kSamples + 1e-12f);
        features[11] = Periodicity(input);
        mEnergy += 0.2f * (energy - mEnergy);
        features[12] = std::log((energy + 1e-12f) / (mEnergy + 1e-12f));
        return features;
    }

    float Score(const Features &features, const Weights &weights) noexcept
    {
        if (mFirst) {
            mHistory.fill(features);
            mFirst = false;
        }
        mHistory[mNext] = features;
        // The exporter folds normalization and the operating point into the
        // biases. Each neuron stores bias, lag-major inputs, then output weight.
        float score = weights.back();
        size_t cursor = 0;
        for (size_t unit = 0; unit < kHidden; ++unit) {
            float value = weights[cursor++];
            for (const size_t lag : kLags) {
                const auto &frame = mHistory[(mNext + mHistory.size() - lag) % mHistory.size()];
                for (const float x : frame) {
                    value += x * weights[cursor++];
                }
            }
            score += std::max(0.0f, value) * weights[cursor++];
        }
        mNext = (mNext + 1) % mHistory.size();
        return score;
    }

   private:
    static float Periodicity(const float *input) noexcept
    {
        float best = 0.0f;
        // Normalized autocorrelation, 80-400 Hz at 16 kHz.
        for (size_t lag = 40; lag <= 200; lag += 2) {
            float cross = 0.0f;
            float energy = 0.0f;
            for (size_t i = lag; i < kSamples; ++i) {
                const float a = input[i];
                const float b = input[i - lag];
                cross += a * b;
                energy += a * a + b * b;
            }
            best = std::max(best, 2.0f * cross / (energy + 1e-12f));
        }
        return best;
    }

    using Splitter = MultiBandSplitter<7, OnePoleLowPass>;
    Splitter mBands{Splitter::CrossoverFrequencies{125, 250, 500, 1000, 2000, 4000}};
    std::array<float, 7> mPrevious{};
    float mEnergy = 0.0f;
    std::array<Features, kLags.back() + 1> mHistory{};
    size_t mNext = 0;
    bool mFirst = true;
};

// One shared control for both ears. The decision for a completed hop can
// only affect the next hop. A brief hold bridges pauses between syllables.
class VoiceControl {
   public:
    float Amount() const noexcept { return mAmount; }

    void Advance(float score) noexcept
    {
        mHits[mNext] = score >= 0.0f;
        mNext = (mNext + 1) % mHits.size();
        if (std::count(mHits.begin(), mHits.end(), true) >= 4) {
            mHold = 10;
        }
        if (mHold > 0) {
            mAmount = 1.0f;
            --mHold;
        } else {
            mAmount = std::max(0.0f, mAmount - 0.125f);
        }
    }

   private:
    std::array<bool, 6> mHits{};
    size_t mNext = 0;
    size_t mHold = 0;
    float mAmount = 0.0f;
};
