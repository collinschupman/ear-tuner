#pragma once

#include <eacp/Core/App/AppEvents.h>
#include <eacp/Core/App/AppShell.h>
#include <eacp/Core/Threads/AsyncScope.h>
#include <eacp/WebView/WebView.h>

#if defined(__APPLE__)
#import <AppKit/AppKit.h>
#include <eacp/Core/ObjC/ObjC.h>
#include <eacp/Graphics/Helpers/ImageConversion-macOS.h>
#elif defined(_WIN32)
#include <eacp/Core/Utils/WinInclude.h>
#include <eacp/Graphics/Helpers/ImageConversion-Windows.h>

#include <commctrl.h>
#include <shellapi.h>
#elif defined(__linux__)
#include <gtk/gtk.h>
#endif

namespace ear_tuner {

inline eacp::Graphics::Image TrayImage()
{
    eacp::Graphics::Image image(40, 40);
    constexpr int heights[] = {5, 11, 17, 9, 4};
    for (int bar = 0; bar < 5; ++bar) {
        for (int x = 4 + bar * 7; x < 8 + bar * 7; ++x) {
            for (int y = 20 - heights[bar]; y < 20 + heights[bar]; ++y) {
                image.set(x, y, {0.46f, 0.86f, 1.0f});
            }
        }
    }
    return image;
}

class DesktopTray {
   public:
    DesktopTray(eacp::Graphics::Window &window, eacp::Graphics::WebView &view, eacp::Callback show)
        : window(window)
        , show(std::move(show))
    {
        const auto image = TrayImage();
#if defined(__APPLE__)
        // EACP's tray wrapper doesn't expose the status item for reachability checks.
        icon.reset([[NSStatusBar systemStatusBar] statusItemWithLength:NSVariableStatusItemLength]);
        auto *symbol = eacp::Graphics::toNSImage(image);
        [symbol setSize:NSMakeSize(18, 18)];
        [symbol setTemplate:YES];
        icon.get().button.image = symbol;
        icon.get().button.toolTip = @"Ear Tuner";
        eacp::Apps::setReopenHandler(this->show);
#elif defined(_WIN32)
        // EACP's Windows tray does not expose whether Explorer accepted the icon.
        notification.cbSize = sizeof(notification);
        notification.hWnd = static_cast<HWND>(window.getHandle());
        notification.uID = 1;
        notification.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
        notification.uCallbackMessage = WM_APP + 37;
        notification.hIcon = eacp::Graphics::toHIcon(image);
        lstrcpynW(notification.szTip, L"Ear Tuner", ARRAYSIZE(notification.szTip));
        listening = SetWindowSubclass(notification.hWnd, HandleMessage, 1,
                                      reinterpret_cast<DWORD_PTR>(this));
#elif defined(__linux__)
        // The WebKit helper has its own process and GTK loop. The EACP window uses XCB.
        gdk_set_allowed_backends("x11");
        if (!gtk_init_check(nullptr, nullptr)) {
            throw std::runtime_error("Could not initialize the GTK desktop menu");
        }
        auto *bytes = g_bytes_new(image.pixels().data(), image.pixels().size());
        auto *pixels = gdk_pixbuf_new_from_bytes(bytes, GDK_COLORSPACE_RGB, TRUE, 8, image.width(),
                                                 image.height(), image.width() * 4);
        icon = gtk_status_icon_new_from_pixbuf(pixels);
        g_object_unref(pixels);
        g_bytes_unref(bytes);
        gtk_status_icon_set_title(icon, "Ear Tuner");
        gtk_status_icon_set_tooltip_text(icon, "Ear Tuner");
        g_signal_connect(icon, "activate", G_CALLBACK(Activate), this);
        g_signal_connect(icon, "popup-menu", G_CALLBACK(Popup), this);
        gtk_status_icon_set_visible(icon, TRUE);
        // A page can only request the menu, never select an action or register a login item.
        view.addScriptMessageHandler("earTunerMenu", [this](const std::string &message) {
            if (message == "open" && popup) {
                gtk_menu_popup(GTK_MENU(popup), nullptr, nullptr, nullptr, nullptr, 0,
                               gtk_get_current_event_time());
            }
        });
        view.addUserScript(
            "window.openEarTunerMenu = () => "
            "window.webkit.messageHandlers.earTunerMenu.postMessage('open');");
        PumpGtk();
#endif
    }

    ~DesktopTray()
    {
#if defined(__APPLE__)
        eacp::Apps::setReopenHandler({});
        if (icon) {
            [[NSStatusBar systemStatusBar] removeStatusItem:icon.get()];
        }
#elif defined(_WIN32)
        if (listening) {
            Shell_NotifyIconW(NIM_DELETE, &notification);
            RemoveWindowSubclass(notification.hWnd, HandleMessage, 1);
        }
        if (notification.hIcon) {
            DestroyIcon(notification.hIcon);
        }
#elif defined(__linux__)
        gtk_status_icon_set_visible(icon, FALSE);
        g_object_unref(icon);
        DestroyPopup();
#endif
    }

    bool Reachable()
    {
#if defined(__APPLE__)
        return icon.get().visible && icon.get().button.image && icon.get().menu.numberOfItems > 0;
#elif defined(_WIN32)
        if (!listening || !notification.hIcon || !GetSubMenu(GetMenu(notification.hWnd), 0)) {
            return false;
        }
        // Explorer loses notification icons when it restarts.
        return Shell_NotifyIconW(NIM_MODIFY, &notification) ||
               Shell_NotifyIconW(NIM_ADD, &notification);
#elif defined(__linux__)
        return gtk_status_icon_is_embedded(icon);
#endif
    }

#if defined(__APPLE__)
    void ActivateForSmokeTest() { [icon.get().menu performActionForItemAtIndex:0]; }
#elif defined(__linux__)
    void ActivateForSmokeTest() { g_signal_emit_by_name(icon, "activate"); }
#endif

    void SetMenu(eacp::Graphics::Menu menu)
    {
#if defined(__linux__)
        DestroyPopup();
        items = std::move(menu);
        popup = gtk_menu_new();
        g_object_ref_sink(popup);
        for (auto &item : items.items) {
            GtkWidget *entry;
            if (item.isSeparator) {
                entry = gtk_separator_menu_item_new();
            } else if (item.isChecked) {
                entry = gtk_check_menu_item_new_with_label(item.title.c_str());
                gtk_check_menu_item_set_active(GTK_CHECK_MENU_ITEM(entry), item.isChecked());
            } else {
                entry = gtk_menu_item_new_with_label(item.title.c_str());
            }
            if (!item.isSeparator) {
                gtk_widget_set_sensitive(entry, item.isEnabled());
                g_signal_connect(entry, "activate", G_CALLBACK(Select), &item);
            }
            gtk_menu_shell_append(GTK_MENU_SHELL(popup), entry);
        }
        gtk_widget_show_all(popup);
#else
        eacp::Graphics::MenuBar bar;
        bar.add(menu);
#if defined(__APPLE__)
        bar.add(eacp::Graphics::standardEditMenu());
#endif
        eacp::Graphics::setApplicationMenuBar(bar, window);
#if defined(__APPLE__)
        icon.get().menu = [[NSApp.mainMenu.itemArray.firstObject.submenu copy] autorelease];
#endif
#endif
    }

   private:
    eacp::Graphics::Window &window;
    eacp::Callback show;

#if defined(__APPLE__)
    eacp::ObjC::Ptr<NSStatusItem> icon;
#elif defined(_WIN32)
    NOTIFYICONDATAW notification{};
    bool listening = false;

    static LRESULT CALLBACK HandleMessage(HWND hwnd, UINT message, WPARAM wParam, LPARAM lParam,
                                          UINT_PTR id, DWORD_PTR data)
    {
        auto &self = *reinterpret_cast<DesktopTray *>(data);
        if (message != self.notification.uCallbackMessage || wParam != self.notification.uID) {
            return DefSubclassProc(hwnd, message, wParam, lParam);
        }
        if (lParam == WM_LBUTTONUP) {
            self.show();
        } else if (lParam == WM_RBUTTONUP) {
            POINT cursor{};
            GetCursorPos(&cursor);
            SetForegroundWindow(hwnd);
            TrackPopupMenu(GetSubMenu(GetMenu(hwnd), 0), TPM_RIGHTBUTTON, cursor.x, cursor.y, 0,
                           hwnd, nullptr);
            PostMessageW(hwnd, WM_NULL, 0, 0);
        }
        return 0;
    }
#elif defined(__linux__)
    GtkStatusIcon *icon = nullptr;
    GtkWidget *popup = nullptr;
    eacp::Graphics::Menu items;
    eacp::Threads::AsyncScope scope;

    void PumpGtk()
    {
        for (int i = 0; i < 16 && g_main_context_iteration(nullptr, FALSE); ++i) {
        }
        scope.callAfter(eacp::Time::MS{50}, [this] { PumpGtk(); });
    }

    static void Activate(GtkStatusIcon *, gpointer data)
    {
        static_cast<DesktopTray *>(data)->show();
    }

    static void Select(GtkMenuItem *, gpointer data)
    {
        auto action = static_cast<eacp::Graphics::MenuItem *>(data)->action;
        action();
    }

    static void Popup(GtkStatusIcon *icon, guint button, guint time, gpointer data)
    {
        if (auto *menu = static_cast<DesktopTray *>(data)->popup) {
            gtk_menu_popup(GTK_MENU(menu), nullptr, nullptr, gtk_status_icon_position_menu, icon,
                           button, time);
        }
    }

    void DestroyPopup()
    {
        if (popup) {
            gtk_widget_destroy(popup);
            g_object_unref(popup);
            popup = nullptr;
        }
    }
#endif
};
}  // namespace ear_tuner
