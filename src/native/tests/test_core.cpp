#include <catch2/catch_approx.hpp>
#include <catch2/catch_test_macros.hpp>

#include "dsp/multi_band_splitter.h"
#include "dsp/multi_band_wide_dynamic_range_compressor.h"
#include "dsp/one_pole_low_pass.h"
#include "dsp/peak_limiter.h"
#include "dsp/wide_dynamic_range_compressor.h"
#include "ear_tuner/audio_block_processor.h"
#include "ear_tuner/control_state.h"
#include "ear_tuner/ear_tuner_processor.h"
#include "ear_tuner/focus_types.h"
#include "http/http_parse.h"

#include <algorithm>
#include <cmath>
#include <limits>

using Catch::Approx;

constexpr float kTestSampleRate = 48000.0f;

float MeasureCompressionGain(float maxGainDb, float threshold, float amplitude)
{
    WideDynamicRangeCompressor compressor;
    compressor.SetSampleRate(kTestSampleRate);
    compressor.SetParameters(maxGainDb, threshold);
    float output = 0.0f;
    for (int sample = 0; sample < 48000; ++sample) {
        output = compressor.Process(amplitude);
    }
    return output / amplitude;
}

float MeasureBandCompressionGain(const std::array<float, 4> &maxGainsDb, float frequency,
                                 float amplitude)
{
    FourBandWideDynamicRangeCompressor<FourBandSplitter<OnePoleLowPass>, WideDynamicRangeCompressor>
        compressor;
    compressor.SetSampleRate(kTestSampleRate);
    compressor.SetParameters(maxGainsDb, 0.125f);
    constexpr float kSampleRate = 48000.0f;
    constexpr float kPi = 3.14159265358979323846f;
    double inputEnergy = 0.0;
    double outputEnergy = 0.0;
    for (int sample = 0; sample < 48000; ++sample) {
        const float input = amplitude * std::sin(2.0f * kPi * frequency * sample / kSampleRate);
        const float output = compressor.Process(input);
        if (sample >= 24000) {
            inputEnergy += input * input;
            outputEnergy += output * output;
        }
    }
    return static_cast<float>(std::sqrt(outputEnergy / inputEnergy));
}

TEST_CASE("focus compression presets preserve modes and strength")
{
    REQUIRE(FocusCompressionGains(FocusMode::Off, 3) == std::array<float, 4>{});
    REQUIRE(FocusCompressionGains(FocusMode::Low, 2) ==
            std::array<float, 4>{6.75f, 3.375f, 0.0f, 0.0f});
    REQUIRE(FocusCompressionGains(FocusMode::Voices, 2) ==
            std::array<float, 4>{0.0f, 3.375f, 6.75f, 0.0f});
    REQUIRE(FocusCompressionGains(FocusMode::HighPitch, 2) ==
            std::array<float, 4>{0.0f, 0.0f, 3.375f, 6.75f});
    REQUIRE(FocusCompressionGains(FocusMode::QuietSounds, 2) ==
            std::array<float, 4>{6.75f, 6.75f, 6.75f, 6.75f});
}

TEST_CASE("focus compression levels use a wider strength curve")
{
    REQUIRE(FocusCompressionGains(FocusMode::Low, 1) ==
            std::array<float, 4>{3.0f, 1.5f, 0.0f, 0.0f});
    REQUIRE(FocusCompressionGains(FocusMode::Low, 2) ==
            std::array<float, 4>{6.75f, 3.375f, 0.0f, 0.0f});
    REQUIRE(FocusCompressionGains(FocusMode::Low, 3) ==
            std::array<float, 4>{10.5f, 5.25f, 0.0f, 0.0f});
}

TEST_CASE("compression knee adapts to maximum gain")
{
    const auto weak = FocusCompressionGains(FocusMode::HighPitch, 1);
    const auto medium = FocusCompressionGains(FocusMode::HighPitch, 2);
    const auto strong = FocusCompressionGains(FocusMode::HighPitch, 3);

    REQUIRE(20.0f * std::log10(EffectiveCompressionThreshold(weak, 0.125f)) == Approx(-18.0618f));
    REQUIRE(20.0f * std::log10(EffectiveCompressionThreshold(medium, 0.125f)) == Approx(-18.0618f));
    REQUIRE(20.0f * std::log10(EffectiveCompressionThreshold(strong, 0.125f)) == Approx(-21.0f));
    REQUIRE(EffectiveCompressionThreshold({36.0f, 0.0f, 0.0f, 0.0f}, 0.125f) == Approx(0.001f));
}

TEST_CASE("wide dynamic range compression favors low-level input")
{
    const float quietGain = MeasureCompressionGain(6.0f, 0.125f, 0.01f);
    const float loudGain = MeasureCompressionGain(6.0f, 0.125f, 0.8f);

    REQUIRE(quietGain == Approx(1.995262f).margin(0.01f));
    REQUIRE(loudGain < quietGain);
    REQUIRE(loudGain >= 1.0f);
    REQUIRE(loudGain < 1.05f);
}

TEST_CASE("focus compression modes favor their target frequency regions")
{
    const auto low = FocusCompressionGains(FocusMode::Low, 2);
    const auto high = FocusCompressionGains(FocusMode::HighPitch, 2);

    REQUIRE(MeasureBandCompressionGain(low, 80.0f, 0.01f) >
            MeasureBandCompressionGain(low, 8000.0f, 0.01f) * 1.3f);
    REQUIRE(MeasureBandCompressionGain(high, 8000.0f, 0.01f) >
            MeasureBandCompressionGain(high, 80.0f, 0.01f) * 1.3f);
}

TEST_CASE("wide dynamic range compression contains non-finite input")
{
    WideDynamicRangeCompressor compressor;
    compressor.SetSampleRate(kTestSampleRate);
    compressor.SetParameters(6.0f, 0.125f);

    REQUIRE(compressor.Process(std::numeric_limits<float>::infinity()) == 0.0f);
    REQUIRE(compressor.Process(std::numeric_limits<float>::quiet_NaN()) == 0.0f);
}

TEST_CASE("four-band compression reconstructs transparently at unity gain")
{
    FourBandWideDynamicRangeCompressor<FourBandSplitter<OnePoleLowPass>, WideDynamicRangeCompressor>
        compressor;
    compressor.SetSampleRate(kTestSampleRate);
    compressor.SetParameters({}, 0.125f);

    for (int sample = 0; sample < 10000; ++sample) {
        const float input = std::sin(sample * 0.071f) * 0.7f;
        REQUIRE(compressor.Process(input) == Approx(input).margin(1e-6f));
    }
}

TEST_CASE("Ear Tuner toggle bypasses selected modes")
{
    REQUIRE(EffectiveFocusMode(false, FocusMode::Voices) == FocusMode::Off);
    REQUIRE(EffectiveFocusMode(true, FocusMode::Voices) == FocusMode::Voices);
}

TEST_CASE("Ear Tuner gates bypass requests")
{
    REQUIRE_FALSE(ActiveWithEarTuner(false, true));
    REQUIRE_FALSE(ActiveWithEarTuner(true, false));
    REQUIRE(ActiveWithEarTuner(true, true));
}

TEST_CASE("Ear Tuner bypass returns the dry signal exactly")
{
    REQUIRE(SelectFocusOutput(FocusMode::Off, 0.25f, 0.75f) == 0.25f);
    REQUIRE(SelectFocusOutput(FocusMode::Voices, 0.25f, 0.75f) == 0.75f);
}

TEST_CASE("PeakLimiter is transparent below its ceiling")
{
    PeakLimiter limiter;
    limiter.SetSampleRate(kTestSampleRate);
    const float silence = limiter.Process(0.0f);
    const float output = limiter.Process(0.5f);

    REQUIRE(silence == 0.0f);
    REQUIRE(output == Approx(0.5f));
}

TEST_CASE("PeakLimiter caps peaks")
{
    PeakLimiter limiter;
    limiter.SetSampleRate(kTestSampleRate);

    REQUIRE(limiter.Process(1.0f) == Approx(PeakLimiter::Ceiling()));
    REQUIRE(limiter.Process(-2.0f) == Approx(-PeakLimiter::Ceiling()));
}

TEST_CASE("PeakLimiter caps every sample during changing overloads")
{
    PeakLimiter limiter;
    limiter.SetSampleRate(kTestSampleRate);
    constexpr std::array<float, 6> kInputs{0.5f, 2.0f, -4.0f, 1.25f, -8.0f, 0.25f};

    for (const float input : kInputs) {
        REQUIRE(std::abs(limiter.Process(input)) <= PeakLimiter::Ceiling());
    }
}

TEST_CASE("PeakLimiter releases smoothly after an overload")
{
    PeakLimiter limiter;
    limiter.SetSampleRate(kTestSampleRate);
    limiter.Process(2.0f);
    const float firstRecovery = limiter.Process(0.5f);

    float recovered = firstRecovery;
    for (int sample = 0; sample < 48000; ++sample) {
        recovered = limiter.Process(0.5f);
    }

    REQUIRE(firstRecovery < 0.5f);
    REQUIRE(recovered == Approx(0.5f).margin(0.0001f));
}

TEST_CASE("PeakLimiter contains non-finite samples")
{
    PeakLimiter limiter;
    limiter.SetSampleRate(kTestSampleRate);

    REQUIRE(limiter.Process(std::numeric_limits<float>::infinity()) == 0.0f);
    REQUIRE(limiter.Process(std::numeric_limits<float>::quiet_NaN()) == 0.0f);
}

TEST_CASE("EarTunerProcessor preserves its dry path")
{
    EarTunerProcessor processor;
    processor.Configure(FocusMode::Off, 2, FocusMode::Off, 2, kTestSampleRate, {});

    StereoFrame output = StereoFrame::FromChannels(0.5f, -0.25f);
    processor.Process(output);

    REQUIRE(output.Left() == Approx(0.5f));
    REQUIRE(output.Right() == Approx(-0.25f));
}

TEST_CASE("EarTunerProcessor ramps processing changes")
{
    EarTunerProcessor processor;
    processor.Configure(FocusMode::Low, 3, FocusMode::Low, 3, kTestSampleRate, {});

    StereoFrame first = StereoFrame::FromChannels(0.5f, 0.5f);
    processor.Process(first);
    REQUIRE(first.Left() == Approx(0.5f).margin(0.001f));

    StereoFrame focused = first;
    for (int sample = 0; sample < 2000; ++sample) {
        focused = StereoFrame::FromChannels(0.5f, 0.5f);
        processor.Process(focused);
    }
    REQUIRE(std::abs(focused.Left() - 0.5f) > 0.05f);

    processor.Configure(FocusMode::Off, 3, FocusMode::Off, 3, kTestSampleRate, {});
    StereoFrame firstBypassed = StereoFrame::FromChannels(0.5f, 0.5f);
    processor.Process(firstBypassed);
    REQUIRE(firstBypassed.Left() == Approx(focused.Left()).margin(0.001f));

    StereoFrame dry = firstBypassed;
    for (int sample = 0; sample < 2000; ++sample) {
        dry = StereoFrame::FromChannels(0.5f, 0.5f);
        processor.Process(dry);
    }
    REQUIRE(dry.Left() == Approx(0.5f));
}

TEST_CASE("EarTunerProcessor keeps its wet chain stable while fading to dry")
{
    EarTunerProcessor fadingProcessor;
    EarTunerProcessor wetReference;
    fadingProcessor.Configure(FocusMode::Low, 3, FocusMode::Low, 3, kTestSampleRate, {});
    wetReference.Configure(FocusMode::Low, 3, FocusMode::Low, 3, kTestSampleRate, {});

    constexpr float kPi = 3.14159265358979323846f;
    constexpr float kFrequency = 80.0f;
    for (int sample = 0; sample < 4000; ++sample) {
        const float input = 0.08f * std::sin(2.0f * kPi * kFrequency * sample / kTestSampleRate);
        StereoFrame fading = StereoFrame::FromChannels(input, input);
        StereoFrame reference = fading;
        fadingProcessor.Process(fading);
        wetReference.Process(reference);
    }

    fadingProcessor.Configure(FocusMode::Off, 3, FocusMode::Off, 3, kTestSampleRate, {});
    constexpr float kFadeSamples = kTestSampleRate * 0.02f;
    for (int sample = 0; sample < 200; ++sample) {
        const float input =
            0.08f * std::sin(2.0f * kPi * kFrequency * (sample + 4000) / kTestSampleRate);
        StereoFrame fading = StereoFrame::FromChannels(input, input);
        StereoFrame reference = fading;
        fadingProcessor.Process(fading);
        wetReference.Process(reference);

        const float wetMix = 1.0f - static_cast<float>(sample + 1) / kFadeSamples;
        const float expected = input + (reference.Left() - input) * wetMix;
        REQUIRE(fading.Left() == Approx(expected).margin(1e-5f));
    }
}

TEST_CASE("EarTunerProcessor keeps the wet chain warm while bypassed")
{
    EarTunerProcessor processor;
    EarTunerProcessor wetReference;
    processor.Configure(FocusMode::Low, 3, FocusMode::Low, 3, kTestSampleRate, {});
    wetReference.Configure(FocusMode::Low, 3, FocusMode::Low, 3, kTestSampleRate, {});
    processor.SetFocusEnabled(false);

    constexpr float kPi = 3.14159265358979323846f;
    constexpr float kFrequency = 80.0f;
    for (int sample = 0; sample < 4000; ++sample) {
        const float input = 0.08f * std::sin(2.0f * kPi * kFrequency * sample / kTestSampleRate);
        StereoFrame bypassed = StereoFrame::FromChannels(input, input);
        StereoFrame reference = bypassed;
        processor.Process(bypassed);
        wetReference.Process(reference);
        if (sample >= 1000) {
            REQUIRE(bypassed.Left() == Approx(input).margin(1e-7f));
        }
    }

    processor.SetFocusEnabled(true);
    const float input = 0.08f * std::sin(2.0f * kPi * kFrequency * 4000 / kTestSampleRate);
    StereoFrame enabled = StereoFrame::FromChannels(input, input);
    StereoFrame reference = enabled;
    processor.Process(enabled);
    wetReference.Process(reference);

    constexpr float kFirstWetMix = 1.0f / (kTestSampleRate * 0.02f);
    const float expected = input + (reference.Left() - input) * kFirstWetMix;
    REQUIRE(enabled.Left() == Approx(expected).margin(1e-6f));
}

TEST_CASE("EarTunerProcessor initializes and ramps output gain")
{
    EarTunerProcessor processor;
    processor.Configure(FocusMode::Off, 2, FocusMode::Off, 2, kTestSampleRate, {}, 0.5f);

    StereoFrame initial = StereoFrame::FromChannels(0.8f, -0.4f);
    processor.Process(initial);
    REQUIRE(initial.Left() == Approx(0.4f));
    REQUIRE(initial.Right() == Approx(-0.2f));

    processor.Configure(FocusMode::Off, 2, FocusMode::Off, 2, kTestSampleRate, {}, 0.0f);
    StereoFrame firstRampSample = StereoFrame::FromChannels(0.8f, -0.4f);
    processor.Process(firstRampSample);
    REQUIRE(firstRampSample.Left() < 0.4f);
    REQUIRE(firstRampSample.Left() > 0.39f);

    StereoFrame silent = firstRampSample;
    for (int sample = 0; sample < 1000; ++sample) {
        silent = StereoFrame::FromChannels(0.8f, -0.4f);
        processor.Process(silent);
    }
    REQUIRE(silent.Left() == Approx(0.0f));
    REQUIRE(silent.Right() == Approx(0.0f));
}

TEST_CASE("EarTunerProcessor keeps dry and focused ears independent")
{
    EarTunerProcessor processor;
    processor.Configure(FocusMode::Low, 2, FocusMode::Off, 2, kTestSampleRate, {});
    constexpr float kAmplitude = 0.01f;
    constexpr float kFrequency = 80.0f;
    constexpr float kSampleRate = 48000.0f;
    constexpr float kPi = 3.14159265358979323846f;
    double leftEnergy = 0.0;
    double rightEnergy = 0.0;

    for (int sample = 0; sample < 48000; ++sample) {
        const float input = kAmplitude * std::sin(2.0f * kPi * kFrequency * sample / kSampleRate);
        StereoFrame output = StereoFrame::FromChannels(input, input);
        processor.Process(output);
        if (sample >= 24000) {
            leftEnergy += output.Left() * output.Left();
            rightEnergy += output.Right() * output.Right();
            REQUIRE(output.Right() == Approx(input).margin(1e-7f));
        }
    }

    REQUIRE(leftEnergy > rightEnergy * 2.0);
}

TEST_CASE("EarTunerProcessor does not limit the dry ear")
{
    EarTunerProcessor processor;
    processor.Configure(FocusMode::Low, 3, FocusMode::Off, 0, kTestSampleRate, {});

    StereoFrame output;
    for (int sample = 0; sample < 2000; ++sample) {
        output = StereoFrame::FromChannels(2.0f, 0.5f);
        processor.Process(output);
    }

    REQUIRE(output.Left() <= PeakLimiter::Ceiling());
    REQUIRE(output.Right() == Approx(0.5f));
}

TEST_CASE("ParseControlQuery accepts the versioned control endpoint")
{
    std::string query;
    REQUIRE(ParseControlQuery("GET /api/v1/control?focus_enabled=1 HTTP/1.1\r\n", query));
    REQUIRE(query == "focus_enabled=1");
}

TEST_CASE("ParseControlQuery keeps the legacy endpoint compatible")
{
    std::string query;
    REQUIRE(ParseControlQuery("GET /?legacy=1 HTTP/1.1\r\n", query));
    REQUIRE(query == "legacy=1");
}

TEST_CASE("ParseControlQuery rejects unknown API versions and paths")
{
    std::string query;
    REQUIRE_FALSE(ParseControlQuery("GET /api/v2/control?focus_enabled=1 HTTP/1.1\r\n", query));
    REQUIRE_FALSE(ParseControlQuery("GET /other?legacy=1 HTTP/1.1\r\n", query));
}

TEST_CASE("ParseParam - finds value")
{
    double v;
    REQUIRE(ParseParam("left=-6&right=3", "left", v));
    REQUIRE(v == Approx(-6.0));
}

TEST_CASE("ParseParam - finds second parameter")
{
    double v;
    REQUIRE(ParseParam("left=-6&right=3", "right", v));
    REQUIRE(v == Approx(3.0));
}

TEST_CASE("ParseParam - returns false for missing key")
{
    double v = 0.0;
    REQUIRE_FALSE(ParseParam("right=3", "left", v));
}

TEST_CASE("ParseParam - handles floating point values")
{
    double v;
    REQUIRE(ParseParam("left=-6.5", "left", v));
    REQUIRE(v == Approx(-6.5));
}

TEST_CASE("ParseParam - handles positive values")
{
    double v;
    REQUIRE(ParseParam("left=12", "left", v));
    REQUIRE(v == Approx(12.0));
}

TEST_CASE("ParseParam - empty query string returns false")
{
    double v = 0.0;
    REQUIRE_FALSE(ParseParam("", "left", v));
}

TEST_CASE("Control parameters require exact names and finite complete values")
{
    double value = 42.0;
    REQUIRE_FALSE(ParseParam("unrelated_left=3", "left", value));
    REQUIRE_FALSE(ParseParam("left=nan", "left", value));
    REQUIRE_FALSE(ParseParam("left=3junk", "left", value));
    REQUIRE(value == 42.0);
    REQUIRE(ParseParam("unrelated_left=3&left=-2.5", "left", value));
    REQUIRE(value == Approx(-2.5));

    REQUIRE(ValidControlParameters("left=-2.5&right=1e300"));
    REQUIRE_FALSE(ValidControlParameters("focus_enabled=1&output_gain=nan"));
    REQUIRE_FALSE(ValidControlParameters("output_gain=inf"));
    REQUIRE_FALSE(ValidControlParameters("output_gain=1e999"));
    REQUIRE_FALSE(ValidControlParameters("output_gain=1junk"));
    REQUIRE_FALSE(ValidControlParameters("output_gain=1&"));
}

TEST_CASE("ParseFocus reads both values for the requested channel")
{
    double mode = -1.0;
    double level = -1.0;

    REQUIRE(ParseFocus("left_mode=4&left_level=3", "left", mode, level));
    REQUIRE(mode == Approx(4.0));
    REQUIRE(level == Approx(3.0));
    REQUIRE_FALSE(ParseFocus("left_mode=4", "left", mode, level));
}

TEST_CASE("SnapshotDspTuning reads the default tuning state")
{
    const EarTunerControlState state;
    const DspTuning tuning = SnapshotDspTuning(state);

    REQUIRE(tuning.mLowGainsDb == std::array<float, 4>{3.0f, 1.5f, 0.0f, 0.0f});
    REQUIRE(tuning.mVoiceGainsDb == std::array<float, 4>{0.0f, 1.5f, 3.0f, 0.0f});
    REQUIRE(tuning.mHighGainsDb == std::array<float, 4>{0.0f, 0.0f, 1.5f, 3.0f});
    REQUIRE(tuning.mQuietMaxGainDb == Approx(3.0f));
    REQUIRE(tuning.mCompressionThreshold == Approx(0.125f));
}

TEST_CASE("UpdateDspTuning updates supplied values and clamps their ranges")
{
    EarTunerControlState state;

    REQUIRE(
        UpdateDspTuning(state,
                        "tune_low_0=-20&tune_voice_3=20&tune_high_2=6&tune_quiet_gain=20&"
                        "tune_compression_threshold=0.001&tune_stereo_link=1.5&tune_comfort=-1"));

    const DspTuning tuning = SnapshotDspTuning(state);
    REQUIRE(tuning.mLowGainsDb[0] == Approx(-12.0f));
    REQUIRE(tuning.mVoiceGainsDb[3] == Approx(12.0f));
    REQUIRE(tuning.mHighGainsDb[2] == Approx(6.0f));
    REQUIRE(tuning.mQuietMaxGainDb == Approx(12.0f));
    REQUIRE(tuning.mCompressionThreshold == Approx(0.01f));
    REQUIRE(tuning.mStereoLink == 1.0f);
    REQUIRE(tuning.mComfort == 0.0f);
}

TEST_CASE("UpdateDspTuning accepts the quiet threshold alias")
{
    EarTunerControlState state;

    REQUIRE(UpdateDspTuning(state, "tune_quiet_threshold=2"));
    REQUIRE(SnapshotDspTuning(state).mCompressionThreshold == Approx(1.0f));
    REQUIRE_FALSE(UpdateDspTuning(state, "unrecognized=2"));
}

TEST_CASE("ProcessAudioBlock copies dry stereo input")
{
    EarTunerControlState control;
    EarTunerProcessor processor;
    const std::array<float, 4> inputLeft{-0.5f, 0.25f, 0.75f, -1.0f};
    const std::array<float, 4> inputRight{0.5f, -0.25f, -0.75f, 1.0f};
    std::array<float, 4> outputLeft{};
    std::array<float, 4> outputRight{};

    ProcessAudioBlock(control, processor, inputLeft.data(), inputRight.data(), outputLeft.data(),
                      outputRight.data(), inputLeft.size(), kTestSampleRate);

    REQUIRE(outputLeft == inputLeft);
    REQUIRE(outputRight == inputRight);
}

TEST_CASE("ProcessAudioBlock treats missing channels as silence")
{
    EarTunerControlState control;
    EarTunerProcessor processor;
    std::array<float, 4> outputLeft{};
    std::array<float, 4> outputRight{};

    ProcessAudioBlock(control, processor, nullptr, nullptr, outputLeft.data(), outputRight.data(),
                      outputLeft.size(), kTestSampleRate);

    REQUIRE(outputLeft == std::array<float, 4>{});
    REQUIRE(outputRight == std::array<float, 4>{});
}

TEST_CASE("ProcessAudioBlock bypass preserves the original stereo signal")
{
    EarTunerControlState control;
    control.mFocusEnabled.store(true);
    control.mFocusBypassed.store(true);
    control.mLeftFocusMode.store(static_cast<uint8_t>(FocusMode::Low));
    control.mRightFocusMode.store(static_cast<uint8_t>(FocusMode::HighPitch));
    EarTunerProcessor processor;
    const std::array<float, 4> inputLeft{-0.5f, 0.25f, 0.75f, -1.0f};
    const std::array<float, 4> inputRight{0.5f, -0.25f, -0.75f, 1.0f};
    std::array<float, 4> outputLeft{};
    std::array<float, 4> outputRight{};

    ProcessAudioBlock(control, processor, inputLeft.data(), inputRight.data(), outputLeft.data(),
                      outputRight.data(), inputLeft.size(), kTestSampleRate);

    REQUIRE(outputLeft == inputLeft);
    REQUIRE(outputRight == inputRight);
}

#if defined(EAR_TUNER_ENABLE_SIMD)
TEST_CASE("SIMD tracks the scalar compressor across blocks and profile changes", "[simd]")
{
    EarTunerControlState control;
    auto native = EarTunerProcessor::ForPlayback(control);
    if (!native.UsesSimd()) {
        SKIP("The CPU does not support the compiled SIMD kernel");
    }
    auto scalar = EarTunerProcessor::ForPlayback(control, EarTunerProcessor::BlockMode::Scalar);
    REQUIRE_FALSE(scalar.UsesSimd());
    control.mFocusEnabled.store(true);
    control.mLeftFocusLevel.store(3);
    control.mRightFocusLevel.store(3);
    control.mVoiceGainsDb[0].store(-3.0f);
    control.mVoiceGainsDb[2].store(12.0f);
    control.mOutputGain.store(1.25f);

    std::array<float, 1024> left, right, expectedLeft, expectedRight;
    uint32_t frames = 0;
    uint32_t differingSamples = 0;
    float peak = 0.0f;
    double squaredError = 0.0;
    const auto compare = [&](float actual, float expected) {
        const float error = actual - expected;
        differingSamples += actual != expected;
        peak = std::max(peak, std::abs(error));
        squaredError += static_cast<double>(error) * error;
    };
    for (float rate : {44100.0f, 48000.0f, 96000.0f}) {
        const auto play = [&](FocusMode l, FocusMode r, float link, float comfort) {
            control.mLeftFocusMode.store(static_cast<uint8_t>(l));
            control.mRightFocusMode.store(static_cast<uint8_t>(r));
            control.mStereoLink.store(link);
            control.mComfort.store(comfort);
            for (uint32_t count : {0u, 1u, 63u, 257u, 1024u, 1024u, 1024u}) {
                for (uint32_t i = 0; i < count; ++i) {
                    const auto t = frames + i;
                    left[i] = (t % 2309 < 300 ? 1.4f : 0.015f) * std::sin(t * 0.23f);
                    right[i] = (t % 1171 < 140 ? 0.95f : 0.03f) * std::cos(t * 0.71f);
                }
                if (count == 257) {
                    left[0] = std::numeric_limits<float>::quiet_NaN();
                    right[100] = std::numeric_limits<float>::infinity();
                }
                const float *inLeft = count == 63 ? nullptr : left.data();
                const float *inRight = count == 1 ? nullptr : right.data();
                ProcessAudioBlock(control, scalar, inLeft, inRight, expectedLeft.data(),
                                  expectedRight.data(), count, rate);
                ProcessAudioBlock(control, native, inLeft, inRight, left.data(), right.data(),
                                  count, rate);
                for (uint32_t i = 0; i < count; ++i) {
                    compare(left[i], expectedLeft[i]);
                    compare(right[i], expectedRight[i]);
                }
                frames += count;
            }
            // Both paths must hand the current detector history back to the scalar frame API.
            auto actual = StereoFrame::FromChannels(0.07f, -0.6f);
            auto expected = actual;
            native.Process(actual);
            scalar.Process(expected);
            compare(actual.Left(), expected.Left());
            compare(actual.Right(), expected.Right());
            ++frames;
        };
        play(FocusMode::Voices, FocusMode::HighPitch, 0.0f, 0.0f);
        play(FocusMode::QuietSounds, FocusMode::QuietSounds, 0.75f, 0.5f);
        play(FocusMode::Voices, FocusMode::Voices, 1.0f, 1.0f);
        play(FocusMode::Off, FocusMode::Low, 1.0f, 0.0f);
        control.mFocusBypassed.store(true);
        play(FocusMode::Voices, FocusMode::Voices, 0.0f, 0.25f);
        control.mFocusBypassed.store(false);
        play(FocusMode::Voices, FocusMode::Voices, 0.0f, 0.25f);
    }
    const double rms = std::sqrt(squaredError / (2 * frames));
    CAPTURE(frames, differingSamples, peak, rms);
    REQUIRE(peak <= 1e-6f);
    REQUIRE(rms <= 1e-7);
}
#endif

#if defined(EAR_TUNER_ENABLE_SPATIAL_LIMITER)
TEST_CASE("Playback aligns dry ears and bypass with limited audio across blocks", "[spatial]")
{
    constexpr auto delay = EarTunerProcessor::kPlaybackDelay;
    EarTunerControlState control;
    auto processor = EarTunerProcessor::ForPlayback(control);
    control.mFocusEnabled = true;
    control.mLeftFocusMode = static_cast<uint8_t>(FocusMode::Low);
    control.mRightFocusMode = static_cast<uint8_t>(FocusMode::Off);
    control.mLeftFocusLevel = 0;
    std::array<float, 257> left{}, right{};
    for (int block = 0; block < 20; ++block) {
        control.mFocusBypassed = block >= 8;
        for (size_t i = 0; i < left.size(); ++i) {
            const auto t = block * left.size() + i;
            left[i] = static_cast<float>(t % 17) / 256;
            right[i] = -static_cast<float>(t % 13) / 32;
        }
        ProcessAudioBlock(control, processor, left.data(), right.data(), left.data(), right.data(),
                          257, kTestSampleRate);
        for (size_t i = 0; i < left.size(); ++i) {
            const auto t = block * left.size() + i;
            const auto source = t < delay ? 0 : t - delay;
            REQUIRE(left[i] == Approx(static_cast<float>(source % 17) / 256).margin(1e-7));
            REQUIRE(right[i] == -static_cast<float>(source % 13) / 32);
        }
    }
    ProcessAudioBlock(control, processor, nullptr, nullptr, left.data(), right.data(), delay,
                      44100);
    for (size_t i = 0; i < delay; ++i) {
        REQUIRE(left[i] == 0);
        REQUIRE(right[i] == 0);
    }
}

TEST_CASE("Playback catches intersample peaks and links attenuation only for matching profiles",
          "[spatial]")
{
    EarTunerControlState control;
    auto processor = EarTunerProcessor::ForPlayback(control);
    control.mFocusEnabled = true;
    control.mLeftFocusLevel = 0;
    control.mRightFocusLevel = 0;
    bool matching = true;
    SECTION("matching") {}
    SECTION("different")
    {
        matching = false;
        control.mRightFocusMode = static_cast<uint8_t>(FocusMode::Low);
    }
    std::array<float, 1024> left, right;
    for (int block = 0; block < 10; ++block) {
        // A quarter-rate sine shifted by pi/4 has peaks sqrt(2) times its samples.
        for (size_t i = 0; i < left.size(); ++i) {
            left[i] = i % 4 < 2 ? 0.83f : -0.83f;
            right[i] = 0.1f;
        }
        ProcessAudioBlock(control, processor, left.data(), right.data(), left.data(), right.data(),
                          1024, kTestSampleRate);
    }
    const float gain = std::abs(left.back()) / 0.83f;
    REQUIRE(std::hypot(left[1022], left[1023]) <= PeakLimiter::Ceiling());
    const float expectedPeak = EarTunerProcessor::kPlaybackDelay == 20 ? 0.750f : 0.841f;
    REQUIRE(std::hypot(left[1022], left[1023]) == Approx(expectedPeak).margin(0.01f));
    REQUIRE(right.back() == Approx(0.1f * (matching ? 0.2f + 0.8f * gain : 1.0f)).margin(1e-5));
}
#endif

TEST_CASE("Stereo link ramps toward the original level difference only for matching profiles")
{
    EarTunerControlState control;
    EarTunerProcessor processor;
    control.mFocusEnabled.store(true);
    control.mLeftFocusMode.store(4);
    control.mRightFocusMode.store(4);
    std::array<float, 1024> inputLeft, inputRight, left, right;
    inputLeft.fill(0.5f);
    inputRight.fill(-0.125f);
    const auto process = [&] {
        ProcessAudioBlock(control, processor, inputLeft.data(), inputRight.data(), left.data(),
                          right.data(), left.size(), kTestSampleRate);
    };
    bool matching = false;
    SECTION("matching") { matching = true; }
    SECTION("different modes") { control.mRightFocusMode.store(2); }
    SECTION("different strengths") { control.mRightFocusLevel.store(3); }
    SECTION("dry ear") { control.mRightFocusMode.store(0); }

    for (int block = 0; block < 48; ++block) {
        process();
    }
    const float nearSide = left.back();
    const float farSide = right.back();
    REQUIRE(UpdateDspTuning(control, "tune_stereo_link=1"));
    process();
    REQUIRE(left.back() == Approx(nearSide).margin(0.0001f));
    REQUIRE(right.front() == Approx(farSide).margin(0.001f));
    if (matching) {
        REQUIRE(right.back() == Approx(-nearSide / 4.0f).margin(0.0001f));
        REQUIRE(right[479] == Approx((farSide + right.back()) / 2.0f).margin(0.001f));
        REQUIRE(right.back() > farSide);
    } else {
        REQUIRE(right.back() == Approx(farSide).margin(0.0001f));
    }
    REQUIRE(UpdateDspTuning(control, "tune_stereo_link=0"));
    process();
    REQUIRE(right.back() == Approx(farSide).margin(0.0001f));
}

TEST_CASE("Comfort keeps quiet gain but reduces loud peaks and recovers for the next quiet cue")
{
    struct Levels {
        float quiet, peak, loud, recovery;
    };
    const auto measure = [](float comfort) {
        EarTunerControlState control;
        EarTunerProcessor processor;
        control.mFocusEnabled.store(true);
        control.mLeftFocusMode.store(4);
        control.mRightFocusMode.store(0);
        control.mComfort.store(comfort);
        std::array<float, 480> input, left, right;
        const auto play = [&](float amplitude, int blocks) {
            for (size_t i = 0; i < input.size(); ++i) {
                input[i] = amplitude * std::sin(2.0f * 3.14159265f * 2000.0f * i / kTestSampleRate);
            }
            for (int block = 0; block < blocks; ++block) {
                ProcessAudioBlock(control, processor, input.data(), input.data(), left.data(),
                                  right.data(), input.size(), kTestSampleRate);
            }
            REQUIRE(right == input);
            return *std::max_element(left.begin(), left.end());
        };
        return Levels{play(0.01f, 100), play(0.5f, 1), play(0.5f, 99), play(0.01f, 11)};
    };
    const auto reference = measure(0.0f);
    const auto comfort = measure(0.5f);
    REQUIRE(comfort.quiet == Approx(reference.quiet).margin(0.00001f));
    REQUIRE(comfort.peak < reference.peak * 0.8f);
    REQUIRE(comfort.loud < reference.loud);
    REQUIRE(comfort.recovery > reference.recovery);
}

TEST_CASE("Invalid samples act like silence without muting subsequent audio")
{
    EarTunerControlState control;
    EarTunerProcessor processor;
    EarTunerProcessor reference;
    std::array<float, 2048> left, right, expectedLeft, expectedRight;
    for (bool enabled : {false, true, true, false}) {
        CAPTURE(enabled);
        control.mFocusEnabled.store(enabled);
        left.fill(0.04f);
        right.fill(-0.06f);
        left[16] = std::numeric_limits<float>::quiet_NaN();
        right[1500] = std::numeric_limits<float>::infinity();
        expectedLeft = left;
        expectedRight = right;
        expectedLeft[16] = 0.0f;
        expectedRight[1500] = 0.0f;
        ProcessAudioBlock(control, processor, left.data(), right.data(), left.data(), right.data(),
                          left.size(), kTestSampleRate);
        ProcessAudioBlock(control, reference, expectedLeft.data(), expectedRight.data(),
                          expectedLeft.data(), expectedRight.data(), left.size(), kTestSampleRate);
        CHECK(std::equal(left.begin(), left.end(), expectedLeft.begin()));
        CHECK(std::equal(right.begin(), right.end(), expectedRight.begin()));
    }
}

TEST_CASE("One ear can fade to None and reverse mid-fade without disturbing the other")
{
    for (bool leftOff : {false, true}) {
        CAPTURE(leftOff);
        EarTunerProcessor processor;
        const auto active = FocusMode::QuietSounds;
        const auto configure = [&](bool both) {
            processor.Configure(both || !leftOff ? active : FocusMode::Off, 2,
                                both || leftOff ? active : FocusMode::Off, 2, kTestSampleRate);
        };
        configure(true);
        const auto dry = StereoFrame::FromChannels(0.05f, -0.05f);
        for (int i = 0; i < 4800; ++i) {
            auto frame = dry;
            processor.Process(frame);
        }
        auto uninterrupted = processor;
        const auto advance = [&](int frames) {
            StereoFrame actual, wet;
            for (int i = 0; i < frames; ++i) {
                actual = wet = dry;
                processor.Process(actual);
                uninterrupted.Process(wet);
            }
            REQUIRE((leftOff ? actual.Right() : actual.Left()) ==
                    (leftOff ? wet.Right() : wet.Left()));
            const auto ear = [leftOff](StereoFrame frame) {
                return leftOff ? frame.Left() : frame.Right();
            };
            return (ear(actual) - ear(dry)) / (ear(wet) - ear(dry));
        };
        configure(false);
        REQUIRE(advance(1) > 0.99f);
        REQUIRE(advance(479) == Approx(0.5f).margin(0.001f));
        configure(true);
        REQUIRE(advance(1) == Approx(0.5f).margin(0.002f));
        REQUIRE(advance(480) == Approx(1.0f));
        configure(false);
        REQUIRE(advance(1000) == 0.0f);
        configure(true);
        REQUIRE(advance(1) < 0.01f);
    }
}

TEST_CASE("ProcessAudioBlock fades active modes to None at every supported test rate")
{
    for (float rate : {44100.0f, 48000.0f, 96000.0f}) {
        for (uint32_t count : {1u, 64u, 257u, 1024u}) {
            CAPTURE(rate, count);
            EarTunerControlState control;
            EarTunerProcessor processor;
            control.mFocusEnabled.store(true);
            control.mLeftFocusMode.store(4);
            control.mRightFocusMode.store(4);
            std::array<float, 1024> input{};
            std::array<float, 1024> left{};
            std::array<float, 1024> right{};
            input.fill(0.05f);
            const auto process = [&] {
                for (uint32_t sample = 0; sample < static_cast<uint32_t>(rate); sample += count) {
                    ProcessAudioBlock(control, processor, input.data(), input.data(), left.data(),
                                      right.data(), count, rate);
                }
            };
            process();
            REQUIRE(left[0] > input[0] * 1.1f);
            const float previous = left[count - 1];
            control.mLeftFocusMode.store(0);
            control.mRightFocusMode.store(0);
            ProcessAudioBlock(control, processor, input.data(), input.data(), left.data(),
                              right.data(), 1, rate);
            REQUIRE(left[0] == Approx(previous).margin(0.001f));
            process();
            for (uint32_t sample = 0; sample < count; ++sample) {
                REQUIRE(left[sample] == input[sample]);
                REQUIRE(right[sample] == input[sample]);
            }
        }
    }
}

TEST_CASE("ProcessAudioBlock leaves either None ear unchanged through overload and recovery")
{
    for (bool leftOff : {false, true}) {
        CAPTURE(leftOff);
        EarTunerControlState control;
        EarTunerProcessor processor;
        control.mFocusEnabled.store(true);
        control.mLeftFocusMode.store(leftOff ? 0 : 1);
        control.mRightFocusMode.store(leftOff ? 1 : 0);
        float left = 0.0f;
        float right = 0.0f;
        for (float dry : {1.0f, -1.0f, 0.5f, -0.5f}) {
            const float inputLeft = leftOff ? dry : 0.05f;
            const float inputRight = leftOff ? 0.05f : dry;
            for (int sample = 0; sample < 2000; ++sample) {
                ProcessAudioBlock(control, processor, &inputLeft, &inputRight, &left, &right, 1,
                                  kTestSampleRate);
                REQUIRE((leftOff ? left : right) == dry);
            }
        }
    }
}

TEST_CASE("ProcessAudioBlock limits focused output after applying output gain")
{
    EarTunerControlState control;
    EarTunerProcessor processor;
    control.mFocusEnabled.store(true);
    control.mLeftFocusMode.store(4);
    control.mRightFocusMode.store(4);
    control.mOutputGain.store(1.5f);
    float left = 0.0f;
    float right = 0.0f;
    for (int sample = 0; sample < 2000; ++sample) {
        const float input = 0.0f;
        ProcessAudioBlock(control, processor, &input, &input, &left, &right, 1, kTestSampleRate);
    }
    for (float gain : {1.5f, 0.5f, 1.5f}) {
        control.mOutputGain.store(gain);
        for (int sample = 0; sample < 4000; ++sample) {
            const float input = sample % 2 == 0 ? 1.0f : -1.0f;
            ProcessAudioBlock(control, processor, &input, &input, &left, &right, 1,
                              kTestSampleRate);
            REQUIRE(std::abs(left) <= PeakLimiter::Ceiling());
            REQUIRE(std::abs(right) <= PeakLimiter::Ceiling());
        }
    }
}
