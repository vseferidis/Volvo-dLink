/* app.h - between the page (QML), the shell and an app's own C code.
 *
 * An app needs no C code: a folder with qml/ is enough. One with C files in src/ defines the three functions app_... below; its page
 * then needs   signal asked(string what, string value)   and a property for each value that the code sets. All of it happens
 * on the main thread; work that can take long belongs on a thread of its own. */
#pragma once
#include <ihu/ihu.h>
#ifdef __cplusplus
extern "C" {
#endif
extern const int app_has_code;                                    /* set by the build */
extern wchar_t g_base[260];                                       /* the app's folder, "\\HDD3\\Qt\\0x000000E9\\"; write only to data\ in it */

void app_start(void);                                             /* once, when the page is there */
void app_tick(void);                                              /* four times a second */
void app_command(const wchar_t *what, const wchar_t *value);      /* asked(what, value) in the page */

void ui_text(const char *property, const wchar_t *s);             /* sets a property at the top of main.qml */
void ui_number(const char *property, int n);
#ifdef __cplusplus
}
#endif
