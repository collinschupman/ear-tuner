#include "ear_tuner/ear_tuner_processor.h"

#if defined(__AVX2__) || defined(__aarch64__) || defined(_M_ARM64)
#include "dsp/simd_four_band_compressor.h"

void EarTunerProcessor::ProcessSimdBlock(const PlanarStereoBlock &block)
{
    SimdFourBandCompressor compressor(mLeftCompressor, mRightCompressor);
    block.Process([&](StereoFrame &frame) {
        ProcessFrame(frame, [&](StereoFrame dry) { return compressor.Process(dry); });
    });
}
#else
void EarTunerProcessor::ProcessSimdBlock(const PlanarStereoBlock &block)
{
    block.Process([this](StereoFrame &frame) { Process(frame); });
}
#endif
