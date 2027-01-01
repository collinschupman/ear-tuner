#include "bilinear.h"
#include "dsp/one_pole_low_pass.h"
#include "ear_tuner/focus_types.h"
#include "lr4.h"

#include <cstdio>

template <typename Splitter>
void Trace()
{
    Splitter splitter;
    splitter.SetSampleRate(48000);
    for (int i = 0; i < 1024; ++i) {
        const auto bands = splitter.Process(i == 0 ? 1.0f : 0.0f);
        std::printf("%.9g %.9g %.9g %.9g\n", bands[0], bands[1], bands[2], bands[3]);
    }
}

int main()
{
    for (auto mode : {FocusMode::Off, FocusMode::Low, FocusMode::Voices, FocusMode::HighPitch,
                      FocusMode::QuietSounds}) {
        for (uint8_t strength = 1; strength <= 3; ++strength) {
            const auto gains = FocusCompressionGains(mode, strength);
            std::printf("%g %g %g %g\n", gains[0], gains[1], gains[2], gains[3]);
        }
    }
    Trace<FourBandSplitter<OnePoleLowPass>>();
    Trace<Bilinear>();
    Trace<ParallelBilinear>();
    Trace<LinkwitzRiley>();
}
