#include "dsp/true_peak_limiter.h"
#include "ear_tuner/audio_block_processor.h"
#include "speech_features.h"

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

namespace {
using Clock = std::chrono::steady_clock;
using Splitter = FourBandSplitter<OnePoleLowPass>;
using Compressor = FourBandWideDynamicRangeCompressor<Splitter, WideDynamicRangeCompressor>;
using Gains = std::array<StereoFrame, 5>;
constexpr auto kMode = FocusMode::QuietSounds;
constexpr uint8_t kLevel = 3;

void ConfigureQuiet(Compressor (&channels)[2], float rate)
{
    const auto gains = FocusCompressionGains(kMode, kLevel);
    for (auto &channel : channels) {
        channel.SetSampleRate(rate);
        channel.SetParameters(
            gains, EffectiveCompressionThreshold(gains, DspTuning{}.mCompressionThreshold));
    }
}

// Only matched, fully wet Quiet Sounds / Strong, unity output and no comfort.
// There is no way to select a lab policy through a live audio host.
class SpatialProcessor {
   public:
    SpatialProcessor(float rate, float link, float bound)
        : mLink(link)
        , mBound(bound)
    {
        ConfigureQuiet(mCompressors, rate);
        for (auto &limiter : mLimiters) {
            limiter.SetSampleRate(rate);
        }
    }

    StereoFrame Process(StereoFrame input, Gains *trace = nullptr) noexcept
    {
        const auto apply = [&](size_t stage, StereoFrame &frame, float l, float r) {
            StereoFrame gains = StereoFrame::FromChannels(1.0f, 1.0f);
            if (mBound > 0.0f) {
                // Only trim the higher gain. Never undo a detector's attenuation.
                gains.SetChannels(std::min(l, r * mBound), std::min(r, l * mBound));
            } else {
                gains.ApplyLinkedGains(l, r, mLink);
            }
            frame.SetChannels(frame.Left() * gains.Left(), frame.Right() * gains.Right());
            if (trace) {
                (*trace)[stage] = gains;
            }
        };
        const auto wet =
            Compressor::ProcessStereoBands(mCompressors[0], mCompressors[1], input, apply);
        return PeakLimiter::ProcessStereoWithGains(
            mLimiters[0], mLimiters[1], wet, PeakLimiter::Ceiling(),
            [&](StereoFrame &frame, float l, float r) { apply(4, frame, l, r); });
    }

   private:
    Compressor mCompressors[2];
    PeakLimiter mLimiters[2];
    float mLink;
    float mBound;
};

// Linear filtering with the *mixture's* gains. The two shadow outputs must
// reconstruct the processed mix, including any numerical or clamping residual.
class Shadow {
   public:
    explicit Shadow(float rate)
    {
        mLeft.SetSampleRate(rate);
        mRight.SetSampleRate(rate);
    }

    StereoFrame Process(float left, float right, const Gains &gains) noexcept
    {
        const auto l = mLeft.Process(left);
        const auto r = mRight.Process(right);
        float outL = 0.0f, outR = 0.0f;
        for (size_t b = 0; b < l.size(); ++b) {
            outL += l[b] * gains[b].Left();
            outR += r[b] * gains[b].Right();
        }
        return StereoFrame::FromChannels(outL * gains.back().Left(), outR * gains.back().Right());
    }

   private:
    Splitter mLeft, mRight;
};

template <size_t N>
size_t Read(std::array<float, N> *rows, size_t count)
{
    static_assert(sizeof(*rows) == N * sizeof(float));
    const auto bytes = std::fread(rows, 1, count * sizeof(*rows), stdin);
    if (std::ferror(stdin) || bytes % sizeof(*rows)) {
        throw std::runtime_error("failed to read complete float32 records");
    }
    const size_t n = bytes / sizeof(*rows);
    for (size_t i = 0; i < n; ++i) {
        for (const float x : rows[i]) {
            if (!std::isfinite(x)) {
                throw std::runtime_error("non-finite lab input");
            }
        }
    }
    return n;
}

template <size_t N>
void Write(const std::array<float, N> *rows, size_t count)
{
    static_assert(sizeof(*rows) == N * sizeof(float));
    if (std::fwrite(rows, sizeof(*rows), count, stdout) != count) {
        throw std::runtime_error("failed to write lab output");
    }
}

struct Timing {
    Clock::duration elapsed{};
    size_t frames = 0;
};

void ConfigureQuiet(EarTunerControlState &control)
{
    control.mFocusEnabled = true;
    control.mLeftFocusMode = static_cast<uint8_t>(kMode);
    control.mRightFocusMode = static_cast<uint8_t>(kMode);
    control.mLeftFocusLevel = kLevel;
    control.mRightFocusLevel = kLevel;
}

Timing Playback(size_t rate, size_t block)
{
    EarTunerControlState control;
    ConfigureQuiet(control);
    auto processor = EarTunerProcessor::ForPlayback(control);
    std::vector<std::array<float, 2>> frames(block);
    std::vector<float> left(block), right(block);
    Timing timing;
    for (size_t pre = rate;;) {
        const auto n = pre ? std::min(pre, block) : Read(frames.data(), block);
        if (!n) {
            return timing;
        }
        for (size_t i = 0; i < n; ++i) {
            left[i] = frames[i][0];
            right[i] = frames[i][1];
        }
        const auto start = Clock::now();
        ProcessAudioBlock(control, processor, left.data(), right.data(), left.data(), right.data(),
                          static_cast<uint32_t>(n), static_cast<float>(rate));
        const auto elapsed = Clock::now() - start;
        if (pre) {
            pre -= n;
            continue;
        }
        timing.elapsed += elapsed;
        timing.frames += n;
        for (size_t i = 0; i < n; ++i) {
            frames[i] = {left[i], right[i]};
        }
        Write(frames.data(), n);
    }
}

Timing Spatial(size_t rate, size_t block, float link, float bound)
{
    const auto sampleRate = static_cast<float>(rate);
    EarTunerControlState control;
    ConfigureQuiet(control);
    control.mStereoLink = link;
    EarTunerProcessor reference(EarTunerProcessor::BlockMode::Scalar);
    SpatialProcessor traced(sampleRate, link, bound);
    SpatialProcessor timed = traced;
    Shadow target(sampleRate), background(sampleRate);
    std::vector<std::array<float, 4>> input(block);
    std::vector<std::array<float, 6>> output(block);
    std::vector<float> l(block), r(block);
    std::vector<StereoFrame> mix(block), wet(block);

    Timing timing;
    // A second of silence settles both the wet/dry fade and the gain detectors.
    for (size_t pre = rate;;) {
        const size_t n = pre ? std::min(pre, block) : Read(input.data(), input.size());
        if (!n) {
            break;
        }
        for (size_t i = 0; i < n; ++i) {
            const auto &x = input[i];
            l[i] = x[0] + x[2];
            r[i] = x[1] + x[3];
            mix[i] = StereoFrame::FromChannels(l[i], r[i]);
        }
        if (bound == 0.0f) {
            ProcessAudioBlock(control, reference, l.data(), r.data(), l.data(), r.data(),
                              static_cast<uint32_t>(n), sampleRate);
        }
        const auto start = Clock::now();
        for (size_t i = 0; i < n; ++i) {
            wet[i] = timed.Process(mix[i]);
        }
        const auto elapsed = Clock::now() - start;
        for (size_t i = 0; i < n; ++i) {
            Gains gains;
            const auto y = traced.Process(mix[i], &gains);
            const float left = bound > 0.0f ? y.Left() : l[i];
            const float right = bound > 0.0f ? y.Right() : r[i];
            if (!(std::abs(wet[i].Left() - left) <= 2e-6f &&
                  std::abs(wet[i].Right() - right) <= 2e-6f)) {
                throw std::runtime_error("spatial render diverged from reference");
            }
            const auto &x = input[i];
            const auto a = target.Process(x[0], x[1], gains);
            const auto b = background.Process(x[2], x[3], gains);
            output[i] = {left, right, a.Left(), a.Right(), b.Left(), b.Right()};
        }
        if (pre) {
            pre -= n;
        } else {
            timing.frames += n;
            timing.elapsed += elapsed;
            Write(output.data(), n);
        }
    }
    return timing;
}

template <typename Weights = SpeechFeatures::Weights>
Weights ReadWeights()
{
    Weights weights;
    if (!Read(&weights, 1)) {
        throw std::runtime_error("missing speech weights");
    }
    return weights;
}

Timing Speech()
{
    const auto weights = ReadWeights();
    Timing timing;
    std::array<float, SpeechFeatures::kRate> clip;
    std::array<SpeechFeatures::Row, SpeechFeatures::kFrames> rows;
    while (Read(&clip, 1)) {
        SpeechFeatures detector;
        const auto start = Clock::now();
        for (size_t i = 0; i < rows.size(); ++i) {
            const auto f = detector.Process(clip.data() + i * SpeechFeatures::kSamples);
            std::copy(f.begin(), f.end(), rows[i].begin());
            rows[i].back() = detector.Score(f, weights);
        }
        timing.elapsed += Clock::now() - start;
        timing.frames += rows.size();
        Write(rows.data(), rows.size());
    }
    return timing;
}

template <typename Detector, bool Lite, size_t Hits, size_t Window>
struct DetectorStream {
    Detector detector;
    VoiceControl<Hits, Window> control;
    std::array<float, Lite ? 0 : SpeechFeatures::kSamples> buffer{};
    size_t used = 0;

    void Run(const float *samples, size_t count, const typename Detector::Weights &weights,
             float margin, float &score) noexcept EAR_TUNER_NONBLOCKING
    {
        for (size_t i = 0; i < count; ++i) {
            if constexpr (Lite) {
                SpeechFrame::Features features;
                if (detector.PushLite(samples[i], features)) {
                    score = detector.Score(features, weights);
                    control.Advance(score - margin);
                }
            } else {
                buffer[used++] = samples[i];
                if (used == buffer.size()) {
                    score = detector.Score(detector.Process(buffer.data()), weights);
                    control.Advance(score);
                    used = 0;
                }
            }
        }
    }
};

template <typename Detector, bool Lite, size_t Hits, size_t Window>
Timing Embedded()
{
    const auto weights = ReadWeights<typename Detector::Weights>();
    DetectorStream<Detector, Lite, Hits, Window> stream;
    std::array<float, 1> margin{};
    if (Lite && !Read(&margin, 1)) {
        throw std::runtime_error("missing detector score margin");
    }
    constexpr size_t block = 16;
    std::array<float, SpeechFeatures::kSamples> input;
    static_assert(input.size() % block == 0);
    std::array<float, input.size() / block + 3> output{};
    Timing timing;
    while (Read(&input, 1)) {
        output[1] = stream.control.Amount();
        output[2] = sizeof(stream);
        for (size_t i = 0; i < input.size(); i += block) {
            const auto start = Clock::now();
            stream.Run(input.data() + i, block, weights, margin[0], output[0]);
            const auto elapsed = Clock::now() - start;
            output[3 + i / block] = std::chrono::duration<float, std::nano>(elapsed).count();
            timing.elapsed += elapsed;
        }
        Write(&output, 1);
        ++timing.frames;
    }
    return timing;
}

Timing Dialogue()
{
    const auto weights = ReadWeights();
    constexpr size_t hop = SpeechFeatures::kSamples;
    constexpr float rate = SpeechFeatures::kRate;
    constexpr auto mode = FocusMode::Voices;
    EarTunerProcessor fixed(EarTunerProcessor::BlockMode::Scalar);
    EarTunerProcessor adaptive(EarTunerProcessor::BlockMode::Scalar);
    fixed.Configure(mode, 2, mode, 2, rate);
    SpeechFeatures detector;
    VoiceControl<> control;
    std::array<std::array<float, 2>, hop> input;
    std::array<float, hop> mono;
    std::array<float, 4 * hop + 1 + SpeechFeatures::Row{}.size()> output;
    Timing timing;
    while (const size_t count = Read(input.data(), hop)) {
        if (count != hop) {
            throw std::runtime_error("expected a complete stereo speech hop");
        }
        const auto start = Clock::now();
        DspTuning tuning;
        for (auto &gain : tuning.mVoiceGainsDb) {
            gain *= control.Amount();
        }
        adaptive.Configure(mode, 2, mode, 2, rate, tuning);
        for (size_t i = 0; i < hop; ++i) {
            mono[i] = 0.5f * (input[i][0] + input[i][1]);
            auto a = StereoFrame::FromChannels(input[i][0], input[i][1]);
            auto b = a;
            fixed.Process(a);
            adaptive.Process(b);
            output[4 * i] = a.Left();
            output[4 * i + 1] = a.Right();
            output[4 * i + 2] = b.Left();
            output[4 * i + 3] = b.Right();
        }
        output[4 * hop] = control.Amount();
        const auto features = detector.Process(mono.data());
        std::copy(features.begin(), features.end(), output.begin() + 4 * hop + 1);
        output.back() = detector.Score(features, weights);
        control.Advance(output.back());
        timing.elapsed += Clock::now() - start;
        ++timing.frames;
        Write(&output, 1);
    }
    return timing;
}

template <typename Limiter>
Timing Peaks(size_t rate, size_t block, bool quiet, Limiter left)
{
    auto right = left;
    Compressor channels[2];
    if (quiet) {
        ConfigureQuiet(channels, static_cast<float>(rate));
        for (size_t i = 0; i < rate; ++i) {
            channels[0].Process(0.0f);
            channels[1].Process(0.0f);
        }
    }
    std::vector<std::array<float, 2>> frames(block);
    Timing timing;
    while (const size_t n = Read(frames.data(), block)) {
        if (quiet) {
            for (size_t i = 0; i < n; ++i) {
                frames[i][0] = channels[0].Process(frames[i][0]);
                frames[i][1] = channels[1].Process(frames[i][1]);
            }
        }
        const auto start = Clock::now();
        for (size_t i = 0; i < n; ++i) {
            frames[i][0] = left.Process(frames[i][0]);
            frames[i][1] = right.Process(frames[i][1]);
        }
        timing.elapsed += Clock::now() - start;
        timing.frames += n;
        Write(frames.data(), n);
    }
    return timing;
}

template <typename T>
T Number(const char *arg, T low, T high)
{
    std::istringstream text(arg);
    T value;
    if (!(text >> value) || !text.eof() || !(value >= low && value <= high)) {
        throw std::runtime_error(std::string("invalid lab parameter: ") + arg);
    }
    return value;
}
}  // namespace

int main(int argc, char **argv)
{
#ifdef _WIN32
    if (_setmode(_fileno(stdin), _O_BINARY) == -1 || _setmode(_fileno(stdout), _O_BINARY) == -1) {
        std::perror("binary mode");
        return 1;
    }
#endif
    try {
        Timing timing;
        if (argc == 2 && std::string(argv[1]) == "speech") {
            timing = Speech();
        } else if (argc == 2 && std::string(argv[1]) == "embedded") {
            timing = Embedded<SpeechFeatures, false, 4, 6>();
        } else if (argc == 2 && std::string(argv[1]) == "embedded-lite") {
            timing = Embedded<SpeechFeatures, true, 2, 3>();
        } else if (argc == 2 && std::string(argv[1]) == "embedded-gru") {
            timing = Embedded<SpeechGru, true, 1, 1>();
        } else if (argc == 2 && std::string(argv[1]) == "dialogue") {
            timing = Dialogue();
        } else if (argc == 4 && std::string(argv[1]) == "playback") {
            timing =
                Playback(Number<size_t>(argv[2], 16000, 96000), Number<size_t>(argv[3], 1, 1024));
        } else if (argc == 6 && std::string(argv[1]) == "peaks") {
            const size_t rate = Number<size_t>(argv[2], 16000, 96000);
            const size_t block = Number<size_t>(argv[3], 1, 1024);
            const std::string source(argv[4]), policy(argv[5]);
            if (source != "direct" && source != "quiet") {
                throw std::runtime_error("expected direct or quiet");
            }
            if (policy == "sample") {
                PeakLimiter reference;
                reference.SetSampleRate(static_cast<float>(rate));
                timing = Peaks(rate, block, source == "quiet", reference);
            } else if (policy == "lookahead" || policy == "adaptive") {
                timing = Peaks(rate, block, source == "quiet",
                               TruePeakLimiter<64>(static_cast<float>(rate), policy == "adaptive"));
            } else if (policy == "adaptive20") {
                timing = Peaks(rate, block, source == "quiet",
                               TruePeakLimiter<20>(static_cast<float>(rate), true));
            } else {
                throw std::runtime_error("expected sample, lookahead, adaptive or adaptive20");
            }
        } else if (argc == 6 && std::string(argv[1]) == "spatial") {
            const size_t rate = Number<size_t>(argv[2], 16000, 96000);
            const size_t block = Number<size_t>(argv[3], 1, 1024);
            const std::string policy(argv[4]);
            if (policy == "bound") {
                timing =
                    Spatial(rate, block, 0.0f, std::pow(10.0f, Number(argv[5], 0.0f, 24.0f) / 20));
            } else if (policy == "fixed") {
                timing = Spatial(rate, block, Number(argv[5], 0.0f, 1.0f), 0.0f);
            } else {
                throw std::runtime_error("expected fixed or bound");
            }
        } else {
            throw std::runtime_error(
                "usage: dsp_lab speech | dialogue | embedded | embedded-lite | embedded-gru | "
                "playback RATE BLOCK "
                "| "
                "spatial RATE BLOCK fixed|bound VALUE | "
                "peaks RATE BLOCK direct|quiet sample|lookahead|adaptive|adaptive20");
        }
        if (!timing.frames || std::fflush(stdout)) {
            throw std::runtime_error("missing samples or output failure");
        }
        const double ns = std::chrono::duration<double, std::nano>(timing.elapsed).count();
        std::fprintf(stderr, "%.6f\n", ns / static_cast<double>(timing.frames));
    } catch (const std::runtime_error &e) {
        std::fprintf(stderr, "dsp_lab: %s\n", e.what());
        return 1;
    }
}
