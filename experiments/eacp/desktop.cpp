#include <eacp/Core/Threads/AsyncScope.h>
#include <eacp/WebView/WebView.h>

#include <iostream>

namespace {
bool smokeTest = false;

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
        view.loadURL("http://127.0.0.1:5173/");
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
    smokeTest = argc == 2 && std::string_view(argv[1]) == "--smoke";
    if (!eacp::Graphics::WebView::isRuntimeAvailable()) {
        std::cerr << "No supported system WebView available\n";
        return 1;
    }
    return eacp::Apps::run<Desktop>();
}
