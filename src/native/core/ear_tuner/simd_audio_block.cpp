#include "ear_tuner/ear_tuner_processor.h"

#include "dsp/simd_four_band_compressor.h"

void EarTunerProcessor::ProcessSimdBlock(const PlanarStereoBlock &block)
{
    SimdFourBandCompressor compressor(mLeftCompressor, mRightCompressor);
    block.Process([&](StereoFrame &frame) {
        ProcessFrame(frame,
                     [&](StereoFrame dry, float link) { return compressor.Process(dry, link); });
    });
}
