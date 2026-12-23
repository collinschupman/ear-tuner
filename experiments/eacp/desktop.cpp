#include <eacp/Core/Threads/AsyncScope.h>
#include <eacp/WebView/WebView.h>

#include <charconv>
#include <iostream>
#include <string_view>

namespace {
bool smokeTest = false;
int port = 5173;

struct Desktop {
    eacp::Graphics::WebView view;
    eacp::Graphics::Window window{view,
                                  {.title = "Ear Tuner - Preview", .width = 860, .height = 700}};

    eacp::Threads::AsyncScope scope;

    Desktop()
    {
        view.onNavigationFailed = [](const auto &error) {
            std::cerr << "Could not load the desktop UI: " << error << '\n';
            eacp::Apps::quit(1);
        };
        if (smokeTest) {
            scope.callAfter(eacp::Time::MS{10000}, [] {
                std::cerr << "Timed out waiting for the settings UI\n";
                eacp::Apps::quit(1);
            });
            view.onNavigationFinished = [this](const auto &) { CheckPage(); };
        }
        view.loadURL("http://127.0.0.1:" + std::to_string(port) + "/");
    }

    void CheckPage()
    {
        view.evaluateJavaScript(
            "document.body.innerText.includes('Enable Ear Tuner') && "
            "document.body.innerText.includes('Adjust Ears Separately') ? 'ready' : 'waiting'",
            [this](const auto &result, const auto &error) {
                if (!error.empty()) {
                    std::cerr << error << '\n';
                    eacp::Apps::quit(1);
                } else if (result == "ready") {
                    std::cout << "Ear Tuner controls rendered\n";
                    eacp::Apps::quit();
                } else {
                    scope.callAfter(eacp::Time::MS{100}, [this] { CheckPage(); });
                }
            });
    }
};
}  // namespace

int main(int argc, char **argv)
{
    for (int i = 1; i < argc; ++i) {
        const std::string_view argument(argv[i]);
        if (argument == "--smoke") {
            smokeTest = true;
        } else if (argument == "--port" && i + 1 < argc) {
            const std::string_view value(argv[++i]);
            const auto end = value.data() + value.size();
            const auto parsed = std::from_chars(value.data(), end, port);
            if (parsed.ec != std::errc{} || parsed.ptr != end || port < 1 || port > 65535) {
                std::cerr << "Expected a loopback port between 1 and 65535\n";
                return 1;
            }
        } else {
            std::cerr << "Usage: desktop [--port PORT] [--smoke]\n";
            return 1;
        }
    }
    if (!eacp::Graphics::WebView::isRuntimeAvailable()) {
        std::cerr << "No supported system WebView available\n";
        return 1;
    }
    return eacp::Apps::run<Desktop>();
}
