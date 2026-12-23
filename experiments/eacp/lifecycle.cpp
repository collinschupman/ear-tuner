#include "ear_tuner/ear_tuner_processor.h"

#include <eacp/Core/Process/Process.h>
#include <eacp/Network/IPC/Channel.h>

#include <chrono>
#include <iostream>
#include <random>
#include <stdexcept>

namespace {
void CheckTransition()
{
    EarTunerProcessor processor;
    processor.Configure(FocusMode::Low, 3, FocusMode::Off, 0, 48000);
    float previous = 0.5f;
    for (int i = 0; i < 4000; ++i) {
        if (i == 2000) {
            processor.SetFocusEnabled(false);
        }
        auto frame = StereoFrame::FromChannels(0.5f, -0.25f);
        processor.Process(frame);
        if (!std::isfinite(frame.Left()) || frame.Right() != -0.25f ||
            (i == 1999 && std::abs(frame.Left() - 0.5f) < 0.05f) ||
            (i == 2000 && std::abs(frame.Left() - previous) > 0.001f)) {
            throw std::runtime_error("Unexpected stereo transition");
        }
        previous = frame.Left();
    }
    if (previous != 0.5f) {
        throw std::runtime_error("Bypass did not return to dry audio");
    }
}
}  // namespace

int main(int argc, char **argv)
try {
    if (argc == 2) {
        auto channel = eacp::IPC::Channel::connect(argv[1], eacp::Time::MS{1000});
        CheckTransition();
        channel.send("dry\n");
        return 0;
    }

    const auto start = std::chrono::steady_clock::now();
    const auto name = "et-" + std::to_string(std::random_device{}());
    eacp::IPC::ChannelServer server(name);
    eacp::Processes::Process child(argv[0], {name});
    if (!child.launched()) {
        throw std::runtime_error("Could not launch DSP probe");
    }
    auto channel = server.accept(eacp::Time::MS{1500});
    if (!channel || channel->receiveLine() != "dry" || child.wait() != 0) {
        throw std::runtime_error("DSP probe failed: " + child.errorOutput());
    }
    const auto elapsed = std::chrono::steady_clock::now() - start;
    std::cout << "Launch, offline processing, IPC and exit: "
              << std::chrono::duration_cast<std::chrono::microseconds>(elapsed).count() << " us\n";
    return 0;
} catch (const std::exception &error) {
    std::cerr << error.what() << '\n';
    return 1;
}
