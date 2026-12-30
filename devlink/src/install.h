/* install.h - handing a package to the unit's own app manager (install.c) */
#pragma once
#include <ihu/ihu.h>

/* The installed app's name and version, from its manifest. 0: no app has this ID */
int installed(unsigned id, wchar_t name[64], unsigned *version);

/* Installs the zip and waits for the end, up to three minutes. 0 when it is done, else what went wrong. The zip is gone afterwards.
 * pulse is called about four times a second; if it returns 0 the waiting ends. */
const wchar_t *install(unsigned id, unsigned version, const wchar_t *zip, int (*pulse)(const wchar_t *step));
