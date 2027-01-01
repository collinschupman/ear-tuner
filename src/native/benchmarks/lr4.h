#pragma once

#include <array>
#include <cmath>

// Offline four-way Linkwitz-Riley prototype. Each split sums to a second-order
// all-pass, so earlier bands must also traverse the later splits' phase shifts.
class LinkwitzRiley {
    struct Biquad {
        float b0{}, b1{}, b2{}, a1{}, a2{}, s1{}, s2{};

        float Process(float x)
        {
            const float y = b0 * x + s1;
            s1 = b1 * x - a1 * y + s2;
            s2 = b2 * x - a2 * y;
            return y;
        }
    };

    struct Split {
        Biquad low1, low2, phase;

        void Configure(double hz, double rate)
        {
            const double k = std::tan(3.141592653589793 * hz / rate);
            const double norm = 1 / (1 + std::sqrt(2.0) * k + k * k);
            const float b = static_cast<float>(k * k * norm);
            const float a1 = static_cast<float>(2 * (k * k - 1) * norm);
            const float a2 = static_cast<float>((1 - std::sqrt(2.0) * k + k * k) * norm);
            low1 = low2 = {b, 2 * b, b, a1, a2};
            phase = {a2, a1, 1, a1, a2};
        }

        float ExtractLow(float &remainder)
        {
            const float low = low2.Process(low1.Process(remainder));
            remainder = phase.Process(remainder) - low;
            return low;
        }
    };

    Split bass, mid, treble;
    Biquad bassMid, bassTreble, midTreble;

   public:
    using CrossoverFrequencies = std::array<float, 3>;
    explicit LinkwitzRiley(CrossoverFrequencies frequencies = {250, 1000, 4000})
        : cuts(frequencies)
    {
    }

    void SetSampleRate(float rate)
    {
        bass.Configure(cuts[0], rate);
        mid.Configure(cuts[1], rate);
        treble.Configure(cuts[2], rate);
        bassMid = mid.phase;
        bassTreble = midTreble = treble.phase;
    }

    std::array<float, 4> Process(float x)
    {
        const float first = bassTreble.Process(bassMid.Process(bass.ExtractLow(x)));
        const float second = midTreble.Process(mid.ExtractLow(x));
        const float third = treble.ExtractLow(x);
        return {first, second, third, x};
    }

   private:
    CrossoverFrequencies cuts;
};
