#include <Miro/JSON/Json.h>
#include <eacp/Core/App/Alert.h>
#include <eacp/Core/Threads/AsyncScope.h>
#include <eacp/Network/HTTP/HttpAsync.h>
#include <eacp/WebView/WebView.h>

#include <charconv>
#include <cstdlib>
#include <iostream>
#include <optional>
#include <string_view>

#include "tray.h"

#if defined(__APPLE__)
#include <unistd.h>
#endif

namespace {
bool smokeTest = false;
int port = 5173;

struct MenuState {
    std::string audio;
    bool background = false;
    bool login = false;
    bool canLogin = false;

    bool operator==(const MenuState &) const = default;
};

struct Desktop {
    const std::string base = "http://127.0.0.1:" + std::to_string(port);
    eacp::Graphics::WebView view;
#if defined(__APPLE__)
    static constexpr auto title = "Ear Tuner";
#else
    static constexpr auto title = "Ear Tuner - Preview";
#endif
    eacp::Graphics::Window window{view,
                                  {.title = title,
                                   .width = 860,
                                   .height = 700,
                                   .hidesOnClose = true,
                                   .applicationIcon = ear_tuner::TrayImage}};

    std::optional<ear_tuner::DesktopTray> tray;
    std::string token;
    MenuState state;
    bool reachable = false;
    bool hidden = false;
    std::string pending;
    unsigned generation = 0;
    eacp::Threads::AsyncScope scope;

    Desktop()
    {
        window.events.onHidden = [this] { Closed(); };
        if (const auto *value = std::getenv("EAR_TUNER_WINDOW_TOKEN"); value && *value) {
            token = value;
            tray.emplace(window, view, [this] { Show(); });
            UpdateMenu();
            Poll();
        }
        view.onNavigationFailed = [](const auto &error) {
            std::cerr << "Could not load the desktop UI: " << error << '\n';
            eacp::Apps::quit(1);
        };
        if (smokeTest) {
            scope.callAfter(eacp::Time::MS{30000}, [] {
                std::cerr << "Timed out waiting for the settings UI\n";
                eacp::Apps::quit(1);
            });
            view.onNavigationFinished = [this](const auto &) { CheckPage(); };
        }
        view.loadURL(base + "/");
    }

    ~Desktop() { eacp::HTTP::cancelAllAsyncRequests(); }

    void Closed()
    {
        if (!tray || !state.background || pending == "background-off" || !tray->Reachable()) {
            eacp::Apps::quit();
            return;
        }
        hidden = true;
        view.evaluateJavaScript("window.dispatchEvent(new Event('ear-tuner:hidden'))");
    }

    void Show()
    {
        hidden = false;
        window.setVisible(true);
        window.toFront();
        view.focusContent();
        RefreshSettings();
    }

    void RefreshSettings()
    {
        view.evaluateJavaScript("window.dispatchEvent(new Event('ear-tuner:settings'))");
    }

    void Poll()
    {
#if defined(__APPLE__)
        if (getppid() == 1) {
            eacp::Apps::quit();
            return;
        }
#endif
        if (const bool available = tray->Reachable(); available != reachable) {
            reachable = available;
            UpdateMenu();
        }
        if (hidden && !reachable) {
            Show();
        }
        if (pending.empty()) {
            Send("status");
        }
        scope.callAfter(eacp::Time::MS{2000}, [this] { Poll(); });
    }

    void Send(const std::string &action)
    {
        if (!pending.empty() && pending != "status") {
            eacp::Apps::showAlert({"Ear Tuner", "Waiting for the previous change to finish."});
            return;
        }
        pending = action;
        auto request = eacp::HTTP::Request::post(base + "/api/desktop-menu",
                                                 "{\"action\":\"" + action + "\"}");
        request.headers["Content-Type"] = "application/json";
        request.headers["X-Ear-Tuner-Window"] = token;
        request.timeout = eacp::Time::MS{5000};
#if defined(__APPLE__)
        if (action == "enable" || action == "bypass") {
            request.timeout = eacp::Time::MS{60000};
            scope.callAfter(eacp::Time::MS{0}, [this] { UpdateMenu(); });
        }
#endif
        request.connectTimeout = eacp::Time::MS{1000};
        request.followRedirects = false;
        request.maxResponseSize = 2048;
        // A change may overtake a read, but a late read must not undo its acknowledgement.
        const auto current = ++generation;
        eacp::HTTP::asyncRequest(request, [this, current, action](const auto &response) {
            if (current != generation) {
                return;
            }
            pending.clear();
            if (response.statusCode == 200) {
                try {
                    const auto json = Miro::Json::parse(response.content);
                    MenuState next{json["audio"].asString(), json["background"].asBool(),
                                   json["login"].asBool(), json["canLogin"].asBool()};
                    if (next != state || action == "enable" || action == "bypass") {
                        state = std::move(next);
                        UpdateMenu();
                    }
                    if (hidden && !state.background) {
                        Show();
                    }
                    if (action == "enable" || action == "bypass") {
                        RefreshSettings();
                    }
                    return;
                } catch (const Miro::Json::Error &error) {
                    std::cerr << "Invalid desktop menu response: " << error.what() << '\n';
                }
            }
            std::cerr << "Desktop command " << action << " failed (" << response.statusCode
                      << "): " << response.error << '\n';
#if defined(__APPLE__)
            if (!smokeTest && (action == "enable" || action == "bypass")) {
                UpdateMenu();
                Show();
                Send("status");
                return;
            }
#endif
            state = {};
            UpdateMenu();
            if (hidden) {
                Show();
            }
            if (smokeTest) {
                eacp::Apps::quit(1);
            } else if (action != "status") {
                eacp::Apps::showAlert({"Ear Tuner",
                                       "Could not confirm the change. Check the "
                                       "desktop menu and try again.",
                                       eacp::Apps::AlertIcon::error});
            }
        });
    }

    void UpdateMenu()
    {
        using eacp::Graphics::MenuItem;
        auto menu = eacp::Graphics::Menu{"Ear Tuner"};
        menu.add(MenuItem::withAction("Show Ear Tuner", [this] { Show(); }));
        menu.addSeparator();
        const auto label = [&menu](std::string title) {
            menu.add(MenuItem::withAction(std::move(title), {}, {}, [] { return false; }));
        };
#if defined(__APPLE__)
        if (pending == "enable" || state.audio == "starting") {
            label("Starting... Allow system audio if asked");
        } else if (pending == "bypass") {
            label("Stopping audio...");
        } else if (state.audio == "waiting_stereo" || state.audio == "no_stereo") {
            label("Stereo output unavailable");
            if (state.audio == "waiting_stereo") {
                menu.add(MenuItem::withAction("Disable Ear Tuner", [this] { Send("bypass"); }));
            } else {
                menu.add(MenuItem::withAction("Enable Ear Tuner", [this] { Send("enable"); }));
            }
        } else if (state.audio == "enabled" || state.audio == "reconnecting") {
            label(state.audio == "enabled" ? "Processing: On" : "Reconnecting to audio...");
            menu.add(MenuItem::withAction("Disable Ear Tuner", [this] { Send("bypass"); }));
        } else if (state.audio == "stopped" || state.audio == "start_failed") {
            label(state.audio == "stopped" ? "Processing: Off" : "Audio failed to start");
            menu.add(MenuItem::withAction("Enable Ear Tuner", [this] { Send("enable"); }));
        } else {
            label("Audio status unavailable");
        }
#else
        if (state.audio == "enabled") {
            label("Processing: On");
            menu.add(MenuItem::withAction("Bypass processing", [this] { Send("bypass"); }));
        } else if (state.audio == "bypassed") {
            label("Processing: Bypassed");
            menu.add(MenuItem::withAction("Enable processing", [this] { Send("enable"); }));
        } else if (state.audio == "stopped") {
            label("Audio stopped");
        } else if (state.audio == "reconnecting") {
            label("Reconnecting to audio...");
        } else {
            label("Audio status unavailable");
        }
#endif
        menu.addSeparator();
        if (!state.audio.empty()) {
            if (reachable || state.background) {
                menu.add(MenuItem::withCheckableAction(
                    "Keep running on close",
                    [this] { Send(state.background ? "background-off" : "background-on"); },
                    [this] { return state.background; }));
            }
            if (!reachable) {
                label("No system tray: closing will quit");
            }
            if (state.canLogin) {
                menu.add(MenuItem::withCheckableAction(
                    "Launch at login", [this] { Send(state.login ? "login-off" : "login-on"); },
                    [this] { return state.login; }));
            } else {
                label("Launch at login requires a packaged app");
            }
            menu.addSeparator();
        }
        menu.add(MenuItem::withAction(
            "Quit Ear Tuner", [] { eacp::Apps::quit(); }, eacp::Graphics::commandKey("q")));
        tray->SetMenu(std::move(menu));
#if defined(__APPLE__)
        const bool menuOnly = (state.audio.empty() || state.background) && tray->Reachable();
        if (menuOnly != (NSApp.activationPolicy == NSApplicationActivationPolicyAccessory)) {
            eacp::Apps::setDockIconVisible(!menuOnly);
        }
#endif
    }

    void CheckPage()
    {
        std::string ready =
            "document.body.innerText.includes('Enable Ear Tuner') && "
            "document.body.innerText.includes('Adjust Ears Separately')";
#if defined(__APPLE__)
        if (tray) {
            ready +=
                " && document.querySelector('details.macSetup')"
                " && document.querySelector('input[type=checkbox]')?.checked === false"
                " && !document.body.innerText.toLowerCase().includes('audio service')";
            if (std::getenv("EAR_TUNER_CHECK_FILTER_TEST")) {
                ready += " && document.body.innerText.includes('Current')"
                         " && document.body.innerText.includes('Bilinear')";
            }
        }
#endif
#if defined(__linux__)
        if (tray) {
            ready += " && document.body.innerText.includes('Desktop menu')";
        }
#endif
        view.evaluateJavaScript(
            ready + " ? 'ready' : 'waiting'", [this](const auto &result, const auto &error) {
                if (!error.empty()) {
                    std::cerr << error << '\n';
                    eacp::Apps::quit(1);
                } else if (result == "ready" && (!tray || !state.audio.empty())) {
                    std::cout << "Ear Tuner controls rendered\n";
                    if (tray) {
                        CheckMenu();
                        return;
                    }
                    eacp::Apps::quit();
                } else {
                    scope.callAfter(eacp::Time::MS{100}, [this] { CheckPage(); });
                }
            });
    }

    void CloseForSmokeTest()
    {
#if defined(__APPLE__)
        [static_cast<NSWindow *>(window.getHandle()) performClose:nil];
#elif defined(_WIN32)
        SendMessageW(static_cast<HWND>(window.getHandle()), WM_CLOSE, 0, 0);
#else
        window.setVisible(false);
        window.events.onHidden();
#endif
    }

    void CheckMenu()
    {
#if defined(__APPLE__)
        const auto expectedAudio = "stopped";
#else
        const auto expectedAudio = "bypassed";
#endif
        if (!state.background || state.login || state.audio != expectedAudio) {
            std::cerr << "Unexpected offline menu state\n";
            eacp::Apps::quit(1);
            return;
        }
        const bool available = tray->Reachable();
#if defined(__APPLE__)
        if (!available || NSApp.activationPolicy != NSApplicationActivationPolicyAccessory) {
            std::cerr << "Expected a menu-bar-only Mac window\n";
            eacp::Apps::quit(1);
            return;
        }
#endif
        if (!available && std::getenv("EAR_TUNER_SMOKE_REQUIRE_TRAY")) {
            scope.callAfter(eacp::Time::MS{100}, [this] { CheckMenu(); });
            return;
        }
        if (available) {
            CloseForSmokeTest();
            if (!hidden || window.isVisible()) {
                std::cerr << "Could not hide the controls\n";
                eacp::Apps::quit(1);
                return;
            }
#if defined(_WIN32)
            const auto hwnd = static_cast<HWND>(window.getHandle());
            SendMessageW(hwnd, WM_COMMAND, GetMenuItemID(GetSubMenu(GetMenu(hwnd), 0), 0), 0);
#else
            tray->ActivateForSmokeTest();
#endif
        }
        CheckReopened(available);
    }

    void CheckReopened(bool wasHidden)
    {
        // X11 confirms the map asynchronously.
        if (wasHidden && (hidden || !window.isVisible())) {
            scope.callAfter(eacp::Time::MS{50}, [this] { CheckReopened(true); });
            return;
        }
        if (wasHidden) {
            std::cout << "Ear Tuner controls hidden and reopened\n";
        }
        Send("background-off");
        CheckClose();
    }

    void CheckClose()
    {
        if (!pending.empty()) {
            scope.callAfter(eacp::Time::MS{50}, [this] { CheckClose(); });
            return;
        }
        if (state.background) {
            eacp::Apps::quit(1);
            return;
        }
#if defined(__APPLE__)
        if (NSApp.activationPolicy != NSApplicationActivationPolicyRegular) {
            std::cerr << "Disabling background mode did not restore the Dock icon\n";
            eacp::Apps::quit(1);
            return;
        }
#endif
        CloseForSmokeTest();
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
