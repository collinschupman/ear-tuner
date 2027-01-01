#include "bilinear.h"
#include "ear_tuner/ear_tuner_processor.h"
#include "lr4.h"

#include <chrono>
#include <cstdio>
#include <cstring>

struct FastRelease : WideDynamicRangeCompressor {
    FastRelease()
        : WideDynamicRangeCompressor(0.005f, 0.050f)
    {
    }
};

// Offline dual-path experiment. Sustained or repeated above-threshold activity
// favors the normal release; isolated hits mostly use the faster one.
class AdaptiveRelease {
   public:
    void SetSampleRate(float rate)
    {
        normal.SetSampleRate(rate);
        fast.SetSampleRate(rate);
        rise = 1 / (rate * 0.150f);
        fall = 1 / (rate * 0.350f);
    }

    void SetParameters(float gain, float threshold)
    {
        normal.SetParameters(gain, threshold);
        fast.SetParameters(gain, threshold);
        knee = threshold;
    }

    float Process(float x)
    {
        const bool loud = std::abs(x) > knee;
        activity += (float(loud) - activity) * (loud ? rise : fall);
        const float a = fast.Process(x);
        const float b = normal.Process(x);
        return a + std::min(1.0f, 2 * activity) * (b - a);
    }

   private:
    WideDynamicRangeCompressor normal;
    FastRelease fast;
    float knee = 0, activity = 0, rise = 0, fall = 0;
};

template <typename Splitter, typename Band = WideDynamicRangeCompressor>
auto MakeCompressor(uint8_t level)
{
    FourBandWideDynamicRangeCompressor<Splitter, Band> compressor;
    const auto gains = FocusCompressionGains(FocusMode::Voices, level);
    compressor.SetSampleRate(48000);
    compressor.SetParameters(
        gains, EffectiveCompressionThreshold(gains, DspTuning{}.mCompressionThreshold));
    return compressor;
}

template <typename Splitter>
double Benchmark()
{
    auto left = MakeCompressor<Splitter>(3);
    auto right = MakeCompressor<Splitter>(3);
    float input[256];
    for (int i = 0; i < 256; ++i) {
        input[i] = 0.2f * std::sin(i * 0.12f) + 0.03f * std::sin(i * 1.4f);
    }
    constexpr int blocks = 4000;
    volatile float sink = 0;
    auto block = [&] {
        float sum = 0;
        for (float x : input) {
            sum += left.Process(x) + right.Process(0.7f * x);
        }
        sink = sum;
    };
    for (int i = 0; i < 200; ++i) {
        block();
    }
    const auto start = std::chrono::steady_clock::now();
    for (int i = 0; i < blocks; ++i) {
        block();
    }
    const auto elapsed = std::chrono::steady_clock::now() - start;
    (void)sink;
    return std::chrono::duration<double, std::micro>(elapsed).count() / blocks;
}

template <typename Process>
int Render(Process process)
{
    for (int i = 0; i < 48000; ++i) {
        process(0.0f);
    }
    float samples[256];
    while (const auto count = std::fread(samples, sizeof(float), 256, stdin)) {
        for (size_t i = 0; i < count; ++i) {
            samples[i] = process(samples[i]);
            if (!std::isfinite(samples[i]) ||
                std::abs(samples[i]) >= PeakLimiter::Ceiling() - 1e-5f) {
                std::fprintf(stderr, "Non-finite output or insufficient limiter headroom\n");
                return 1;
            }
        }
        if (std::fwrite(samples, sizeof(float), count, stdout) != count) {
            return 1;
        }
    }
    return std::ferror(stdin) || std::fflush(stdout) != 0;
}

template <typename Splitter, typename Band = WideDynamicRangeCompressor>
int RenderPrototype(uint8_t level)
{
    auto compressor = MakeCompressor<Splitter, Band>(level);
    return Render([&](float x) { return compressor.Process(x); });
}

// One channel per invocation. The listening comparison includes output limiting,
// unlike the measurement mode which rejects peaks that would trigger it.
template <typename Splitter>
int Listen()
{
    auto compressor = MakeCompressor<Splitter>(3);
    PeakLimiter limiter;
    limiter.SetSampleRate(48000);
    for (int i = 0; i < 48000; ++i) {
        compressor.Process(0);
    }
    float x;
    while (std::fread(&x, sizeof(x), 1, stdin) == 1) {
        const float y = limiter.Process(compressor.Process(x));
        if (std::fwrite(&y, sizeof(y), 1, stdout) != 1) {
            return 1;
        }
    }
    return std::ferror(stdin) || std::fflush(stdout) != 0;
}

int main(int argc, char **argv)
{
    if (argc == 2 && std::strcmp(argv[1], "--listen-current") == 0) {
        return Listen<FourBandSplitter<OnePoleLowPass>>();
    }
    if (argc == 2 && std::strcmp(argv[1], "--listen-bilinear") == 0) {
        return Listen<Bilinear>();
    }
    if (argc == 2 && std::strcmp(argv[1], "--bench") == 0) {
        using Current = FourBandSplitter<OnePoleLowPass>;
        const auto benchmarks = std::array{Benchmark<Current>, Benchmark<Bilinear>,
                                           Benchmark<ParallelBilinear>, Benchmark<LinkwitzRiley>};
        for (size_t i = 0; i < 12; ++i) {
            std::array<double, 4> times{};
            for (size_t j = 0; j < benchmarks.size(); ++j) {
                const auto index = (i + j) % benchmarks.size();
                times[index] = benchmarks[index]();
            }
            std::printf("%.6f,%.6f,%.6f,%.6f\n", times[0], times[1], times[2], times[3]);
        }
        return 0;
    }
    if ((argc != 2 && argc != 3) || std::strlen(argv[1]) != 1 || argv[1][0] < '0' ||
        argv[1][0] > '3') {
        std::fprintf(
            stderr,
            "Expected strength 0-3 [--bilinear|--parallel|--lr4|--fast|--adaptive] or --bench\n");
        return 1;
    }
    const auto level = static_cast<uint8_t>(argv[1][0] - '0');
    if (argc == 3) {
        if (std::strcmp(argv[2], "--fast") == 0) {
            return RenderPrototype<FourBandSplitter<OnePoleLowPass>, FastRelease>(level);
        }
        if (std::strcmp(argv[2], "--adaptive") == 0) {
            return RenderPrototype<FourBandSplitter<OnePoleLowPass>, AdaptiveRelease>(level);
        }
        if (std::strcmp(argv[2], "--bilinear") == 0) {
            return RenderPrototype<Bilinear>(level);
        }
        if (std::strcmp(argv[2], "--parallel") == 0) {
            return RenderPrototype<ParallelBilinear>(level);
        }
        if (std::strcmp(argv[2], "--lr4") == 0) {
            return RenderPrototype<LinkwitzRiley>(level);
        }
        std::fprintf(stderr, "Unknown filter: %s\n", argv[2]);
        return 1;
    }
    EarTunerProcessor processor(EarTunerProcessor::BlockMode::Scalar);
    processor.Configure(FocusMode::Voices, level, FocusMode::Voices, level, 48000);
    return Render([&](float x) {
        auto frame = StereoFrame::FromChannels(x, x);
        processor.Process(frame);
        return frame.Left();
    });
}
