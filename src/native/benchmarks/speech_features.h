#pragma once

#include "dsp/multi_band_splitter.h"
#include "dsp/one_pole_low_pass.h"

#include <algorithm>
#include <array>
#include <cmath>

// Offline speech-presence experiment. Each decision uses a completed 20 ms
// frame and earlier state, never later samples or the isolated speech stem.
class SpeechFrame {
   public:
    static constexpr size_t kRate = 16000;
    static constexpr size_t kFrames = 50;
    static constexpr size_t kSamples = kRate / kFrames;
    using Features = std::array<float, 13>;
    using Row = std::array<float, Features{}.size() + 1>;
    SpeechFrame() { mBands.SetSampleRate(kRate); }

    Features Process(const float *input) noexcept
    {
        for (size_t i = 0; i < kSamples; ++i) {
            Accumulate(input[i]);
        }
        return Finish(Periodicity(input));
    }

    // Use a separate instance and weights trained without periodicity. No hop buffer.
    bool PushLite(float sample, Features &features) noexcept
    {
        Accumulate(sample);
        if (mFrame.count != kSamples) {
            return false;
        }
        features = Finish(0.0f);
        return true;
    }

   private:
    struct Frame {
        std::array<float, 7> power{};
        float energy = 0, peak = 0;
        size_t count = 0, crossings = 0;
        bool negative = false;
    } mFrame;

    void Accumulate(float sample) noexcept
    {
        const auto bands = mBands.Process(sample);
        for (size_t b = 0; b < bands.size(); ++b) {
            mFrame.power[b] += bands[b] * bands[b];
        }
        mFrame.energy += sample * sample;
        mFrame.peak = std::max(mFrame.peak, std::abs(sample));
        mFrame.crossings += mFrame.count && (sample < 0) != mFrame.negative;
        mFrame.negative = sample < 0;
        ++mFrame.count;
    }

    Features Finish(float periodicity) noexcept
    {
        const auto &[power, energy, peak, count, crossings, negative] = mFrame;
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
        features[11] = periodicity;
        mEnergy += 0.2f * (energy - mEnergy);
        features[12] = std::log((energy + 1e-12f) / (mEnergy + 1e-12f));
        mFrame = {};
        return features;
    }

    static float Periodicity(const float *input) noexcept;
    using Splitter = MultiBandSplitter<7, OnePoleLowPass>;
    Splitter mBands{Splitter::CrossoverFrequencies{125, 250, 500, 1000, 2000, 4000}};
    std::array<float, 7> mPrevious{};
    float mEnergy = 0.0f;
};

class SpeechFeatures : public SpeechFrame {
   public:
    static constexpr std::array<size_t, 3> kLags{0, 2, 6};
    static constexpr size_t kHidden = 16;
    using Weights = std::array<float, kHidden *(kLags.size() * Features{}.size() + 2) + 1>;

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
    std::array<Features, kLags.back() + 1> mHistory{};
    size_t mNext = 0;
    bool mFirst = true;
};

inline float SpeechFrame::Periodicity(const float *input) noexcept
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

class SpeechGru : public SpeechFrame {
   public:
    static constexpr size_t kHidden = 8;
    static constexpr size_t kInputs = Features{}.size() - 1;
    using Weights = std::array<float, 3 * kHidden *(kInputs + kHidden + 2) + kHidden + 1>;

    float Score(const Features &features, const Weights &weights) noexcept
    {
        // Unit-major reset, update, candidate. Keep the two biases separate:
        // PyTorch resets only the recurrent contribution to the candidate.
        const float *w = weights.data();
        std::array<float, kHidden> next;
        for (size_t i = 0; i < kHidden; ++i) {
            auto gate = [&](float reset) {
                float input = *w++;
                for (size_t j = 0; j < kInputs - 1; ++j) {
                    input += features[j] * *w++;
                }
                input += features.back() * *w++;  // skip periodicity
                float recurrent = *w++;
                for (float h : mState) {
                    recurrent += h * *w++;
                }
                return input + reset * recurrent;
            };
            const float reset = Sigmoid(gate(1));
            const float update = Sigmoid(gate(1));
            const float candidate = std::tanh(gate(reset));
            next[i] = candidate + update * (mState[i] - candidate);
        }
        mState = next;
        float score = weights.back();
        for (float h : mState) {
            score += h * *w++;
        }
        return score;
    }

   private:
    static float Sigmoid(float x) noexcept
    {
        const float e = std::exp(-std::abs(x));
        return (x < 0 ? e : 1.0f) / (1.0f + e);
    }
    std::array<float, kHidden> mState{};
};

// One shared control for both ears. The decision for a completed hop can
// only affect the next hop. A brief hold bridges pauses between syllables.
template <size_t Hits = 4, size_t Window = 6>
class VoiceControl {
    static_assert(Hits > 0 && Hits <= Window);

   public:
    float Amount() const noexcept { return mAmount; }

    void Advance(float score) noexcept
    {
        mHits[mNext] = score >= 0.0f;
        mNext = (mNext + 1) % mHits.size();
        if (std::count(mHits.begin(), mHits.end(), true) >= static_cast<int>(Hits)) {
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
    std::array<bool, Window> mHits{};
    size_t mNext = 0;
    size_t mHold = 0;
    float mAmount = 0.0f;
};
