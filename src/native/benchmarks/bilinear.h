#pragma once

#include "dsp/multi_band_splitter.h"

#include <cmath>

// Trapezoidal integrator with prewarping at the requested crossover.
class BilinearLowPass {
   public:
    explicit BilinearLowPass(float hz)
        : cutoff(hz)
    {
    }

    void SetSampleRate(float rate)
    {
        const double k = std::tan(3.141592653589793 * cutoff / rate);
        coefficient = static_cast<float>(k / (1 + k));
    }

    float Process(float x)
    {
        const float delta = coefficient * (x - state);
        const float y = state + delta;
        state = y + delta;
        return y;
    }

   private:
    float cutoff;
    float coefficient = 0;
    float state = 0;
};

using Bilinear = FourBandSplitter<BilinearLowPass>;

// Instead of filtering successive remainders, difference adjacent low-pass
// outputs. The sum still telescopes to x, but the detector inputs differ.
class ParallelBilinear {
   public:
    using CrossoverFrequencies = Bilinear::CrossoverFrequencies;
    explicit ParallelBilinear(CrossoverFrequencies cuts = {250, 1000, 4000})
        : low(cuts[0])
        , mid(cuts[1])
        , high(cuts[2])
    {
    }

    void SetSampleRate(float rate)
    {
        low.SetSampleRate(rate);
        mid.SetSampleRate(rate);
        high.SetSampleRate(rate);
    }

    std::array<float, 4> Process(float x)
    {
        const float a = low.Process(x);
        const float b = mid.Process(x);
        const float c = high.Process(x);
        return {a, b - a, c - b, x - c};
    }

   private:
    BilinearLowPass low, mid, high;
};
