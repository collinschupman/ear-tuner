#pragma once

#include "dsp/stereo_frame.h"

#include <array>
#include <cstddef>
#include <utility>

/**
 * Applies independent wide-dynamic-range compression to frequency bands.
 *
 * The input is split into bands, each band is processed by its own compressor,
 * and the compressed samples are summed to form the mono output.
 *
 * @tparam BandCount Number of frequency bands.
 * @tparam BandSplitter Splitter whose output contains BandCount samples.
 * @tparam BandCompressor Compressor type with SetSampleRate, SetParameters,
 *                        and Process methods. Stereo linking also requires UpdateGain.
 */
template <size_t BandCount, typename BandSplitter, typename BandCompressor>
class MultiBandWideDynamicRangeCompressor {
   public:
    /** Creates a processor using the splitter's default configuration. */
    MultiBandWideDynamicRangeCompressor() noexcept
        : mSplitter()
    {
    }

    /**
     * Creates a processor with explicit crossover frequencies.
     *
     * @param crossoverFrequencies Crossover frequencies accepted by the
     *                             splitter, typically in Hz.
     */
    explicit MultiBandWideDynamicRangeCompressor(
        const typename BandSplitter::CrossoverFrequencies &crossoverFrequencies) noexcept
        : mSplitter(crossoverFrequencies)
    {
    }

    /** Forwards constructor arguments to the splitter. */
    template <typename... SplitterArguments>
    explicit MultiBandWideDynamicRangeCompressor(SplitterArguments &&...splitterArguments) noexcept
        : mSplitter(std::forward<SplitterArguments>(splitterArguments)...)
    {
    }

    /**
     * Updates the sample rate and forwards optional timing controls to each compressor.
     *
     * @param sampleRate Audio sample rate in samples per second.
     */
    template <typename... Timing>
    void SetSampleRate(float sampleRate, Timing... timing) noexcept
    {
        mSplitter.SetSampleRate(sampleRate);
        for (auto &compressor : mCompressors) {
            compressor.SetSampleRate(sampleRate, timing...);
        }
    }

    /**
     * Sets the per-band maximum gain and shared threshold.
     *
     * @param maxGainsDb Maximum gain in dB for each band.
     * @param threshold Shared threshold passed to each band compressor; its
     *                  units and valid range are defined by BandCompressor.
     */
    void SetParameters(const std::array<float, BandCount> &maxGainsDb, float threshold) noexcept
    {
        for (size_t band = 0; band < mCompressors.size(); ++band) {
            mCompressors[band].SetParameters(maxGainsDb[band], threshold);
        }
    }

    /**
     * Processes one mono input sample through the multiband compressor.
     *
     * @param input Input sample.
     * @return Sum of the processed band samples.
     */
    float Process(float input) noexcept
    {
        const std::array<float, BandCount> bands = mSplitter.Process(input);
        float output = 0.0f;
        for (size_t band = 0; band < bands.size(); ++band) {
            output += mCompressors[band].Process(bands[band]);
        }
        return output;
    }

    /** Link corresponding bands after detection to retain independent release histories. */
    static StereoFrame ProcessStereo(MultiBandWideDynamicRangeCompressor &left,
                                     MultiBandWideDynamicRangeCompressor &right, StereoFrame input,
                                     float link) noexcept
    {
        if (link == 0.0f) {
            return StereoFrame::FromChannels(left.Process(input.Left()),
                                             right.Process(input.Right()));
        }
        return ProcessStereoBands(left, right, input,
                                  [link](size_t, StereoFrame &pair, float l, float r) {
                                      pair.ApplyLinkedGains(l, r, link);
                                  });
    }

    /** Let a gain policy observe or coordinate the pair after both detectors advance. */
    template <typename ApplyGains>
    static StereoFrame ProcessStereoBands(MultiBandWideDynamicRangeCompressor &left,
                                          MultiBandWideDynamicRangeCompressor &right,
                                          StereoFrame input, ApplyGains apply) noexcept
    {
        const auto leftBands = left.mSplitter.Process(input.Left());
        const auto rightBands = right.mSplitter.Process(input.Right());
        float sumLeft = 0.0f;
        float sumRight = 0.0f;
        for (size_t band = 0; band < BandCount; ++band) {
            auto pair = StereoFrame::FromChannels(leftBands[band], rightBands[band]);
            apply(band, pair, left.mCompressors[band].UpdateGain(pair.Left()),
                  right.mCompressors[band].UpdateGain(pair.Right()));
            sumLeft += pair.Left();
            sumRight += pair.Right();
        }
        return StereoFrame::FromChannels(sumLeft, sumRight);
    }

   private:
    friend class SimdFourBandCompressor;

    BandSplitter mSplitter;
    std::array<BandCompressor, BandCount> mCompressors;
};

/** Convenience alias for a four-band compressor. */
template <typename BandSplitter, typename BandCompressor>
using FourBandWideDynamicRangeCompressor =
    MultiBandWideDynamicRangeCompressor<4, BandSplitter, BandCompressor>;