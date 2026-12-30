/* permit.c - how the unit lets a connection out. From the internet-requests sample of x119/OpenIHU (MIT).
 *
 * The unit's firewall refuses an ordinary connect() with error 10013. A hard permit for our one port is always added; only if
 * that is not enough is the Mac registered with the unit's network framework too, because just one app can have that at a time. */
#include "wire.h"

/* ---- 1. the host, registered with QVICIFStreamCore in QtVictoriaIF.dll: only on the main thread ---------------------- */

typedef struct { const char *p; unsigned n; } stream_text;              /* n: without the 0 at the end */
typedef struct { void *const *vtable; } stream_callback;

static void *(*stream_instance)(void);
static int (*stream_set_on)(void *core, const stream_callback *, unsigned short);      /* returns a C++ bool: only the lowest byte counts */
static int (*stream_set_off)(void *core);
static int (*stream_connect)(void *core, const stream_text *url, unsigned short, int, const stream_text *);
static int (*stream_control)(void *core, int what);                     /* 0 start, 1 stop */

static void *g_core;                                                    /* set while a host is registered */

/* The framework calls the third function with its answer. In the car it never did; 2 seconds of silence mean yes. */
static void on_nothing(void *me) {}
static void on_status(void *me, int status, const void *data, unsigned n) { ihu_log(L"[permit] framework says %d (0 is yes)", status); }
static void *const g_vtable[4] = { (void *)on_nothing, (void *)on_nothing, (void *)on_status, (void *)on_nothing };
static const stream_callback g_callback = { g_vtable };

void permit_ask(const char *address)                          /* "https://<host>:443/" or "http://<host>:80/" */
{
  static const stream_text none = { "", 0 };
  const stream_text url = { address, strlen(address) };
  int on, a = 0, b = 0;
  if (!stream_control) {                                                /* loaded while running: in the import table it could keep the app from starting */
    HANDLE m = LoadLibraryW(L"QtVictoriaIF.dll");
    if (!m) { ihu_log(L"[permit] no QtVictoriaIF.dll, error %u", GetLastError()); return; }
    stream_instance = GetProcAddressW(m, L"?GetInstance@QVICIFStreamCore@@SAPAV1@XZ");
    stream_set_on = GetProcAddressW(m, L"?SetOnEventCallback@QVICIFStreamCore@@QAA_NPAVAbstractQVICIFStreamCoreCallback@@G@Z");
    stream_set_off = GetProcAddressW(m, L"?SetOffEventCallback@QVICIFStreamCore@@QAA_NXZ");
    stream_connect = GetProcAddressW(m, L"?RequestStreamConnection@QVICIFStreamCore@@QBA?AW4QVICIF_RES_TYPE@1@UQVICIF_Common_String@@GW4QVICIF_STREAM_TYPE@1@0@Z");
    if (stream_instance && stream_set_on && stream_set_off && stream_connect)
      stream_control = GetProcAddressW(m, L"?RequestStreamControl@QVICIFStreamCore@@QBA?AW4QVICIF_RES_TYPE@1@W4QVICIF_CONTROL_TYPE@1@@Z");
    if (!stream_control) { ihu_log(L"[permit] QtVictoriaIF.dll lacks a function"); return; }
  }
  if (g_core) return;
  g_core = stream_instance();
  if (!g_core) { ihu_log(L"[permit] no StreamCore"); return; }
  on = stream_set_on(g_core, &g_callback, 100) & 0xff;
  if (!on) g_core = 0;                                                  /* somebody else has it */
  else if ((a = stream_connect(g_core, &url, 1, 0, &none)) == 1) b = stream_control(g_core, 0);
  ihu_log(L"[permit] host registered: %d %d %d (1 1 1 is good)", on, a, b);
}

void permit_return(void)
{
  if (!g_core) return;
  stream_control(g_core, 1);
  stream_set_off(g_core);
  g_core = 0;
}

/* ---- 2. the permit in the Windows firewall ----------------------------------------------------------------------------- */

typedef struct { unsigned a; unsigned short b, c; BYTE d[8]; } fw_guid; /* the 32-bit layouts of fwpmtypes.h */
typedef struct { unsigned type; union { unsigned u; const void *p; } v; } fw_value;
typedef struct { fw_guid field; unsigned match; fw_value value; } fw_condition;
typedef struct { fw_guid key; const wchar_t *name, *text; unsigned flags, wait, pid; const void *sid; const wchar_t *user; BOOL kernel; } fw_session;
typedef struct { fw_guid key; const wchar_t *name, *text; unsigned flags; const void *provider; unsigned blob[2]; unsigned short weight, pad; } fw_sublayer;
typedef struct {
  fw_guid key; const wchar_t *name, *text; unsigned flags; const void *provider; unsigned blob[2];
  fw_guid layer, sublayer; fw_value weight; unsigned nconditions; fw_condition *conditions; unsigned action; fw_guid callout;
  unsigned pad, context[4]; void *reserved; unsigned pad2, id[2]; fw_value effective;
} fw_filter;
_Static_assert(sizeof(fw_condition) == 28 && sizeof(fw_session) == 48 && sizeof(fw_sublayer) == 44 && sizeof(fw_filter) == 152, "fwpmtypes.h");

static const fw_guid LAYER_CONNECT_V4 = { 0xc38d57d1, 0x05a7, 0x4c33, { 0x90, 0x4f, 0x7f, 0xbc, 0xee, 0xe6, 0x0e, 0x82 } };
static const fw_guid PROTOCOL = { 0x3971ef2b, 0x623e, 0x4f9a, { 0x8c, 0xb1, 0x6e, 0x79, 0xb8, 0x06, 0xb9, 0xa7 } };
static const fw_guid REMOTE_PORT = { 0xc35a604d, 0xd22b, 0x4e1a, { 0x91, 0xb4, 0x68, 0xf6, 0x74, 0xee, 0x67, 0x4b } };
static const fw_guid OUR_SUBLAYER = { 0x71d2a94c, 0x0c6e, 0x4b57, { 0xa1, 0x4e, 0x93, 0x2f, 0x5b, 0xc8, 0x17, 0xe8 } };

void permit_firewall(int port)
{
  static const unsigned HIGHEST[2] = { 0xffffffffu, 0xffffffffu };
  static HANDLE engine;                                                 /* stays open: the rules go when it is closed, at the latest with the app */
  HANDLE m = LoadLibraryW(L"fwpuclnt.dll"), e = 0;
  DWORD (*engine_open)(const wchar_t *, unsigned, void *, const fw_session *, HANDLE *) = m ? GetProcAddressW(m, L"FwpmEngineOpen0") : 0;
  DWORD (*sublayer_add)(HANDLE, const fw_sublayer *, void *) = m ? GetProcAddressW(m, L"FwpmSubLayerAdd0") : 0;
  DWORD (*filter_add)(HANDLE, const fw_filter *, void *, unsigned *) = m ? GetProcAddressW(m, L"FwpmFilterAdd0") : 0;
  fw_session session = { .name = APP_NAME, .text = APP_NAME, .flags = 1 };      /* 1: dynamic */
  fw_sublayer layer = { .key = OUR_SUBLAYER, .name = APP_NAME, .text = APP_NAME, .weight = 0xffff };
  DWORD r;
  if (engine) return;
  if (!engine_open || !sublayer_add || !filter_add) { ihu_log(L"[permit] no firewall functions"); return; }
  r = engine_open(0, 10, 0, &session, &e);
  if (r) { ihu_log(L"[permit] firewall cannot be opened: %x", (unsigned)r); return; }
  r = sublayer_add(e, &layer, 0);
  ihu_log(L"[permit] firewall layer: %x (0 is good)", (unsigned)r);
  {
    unsigned id[2];
    fw_condition when[2] = { { PROTOCOL, 0, { 1, { 6 } } }, { REMOTE_PORT, 0, { 2, { (unsigned)port } } } };
    fw_filter f = { .name = APP_NAME, .text = APP_NAME, .layer = LAYER_CONNECT_V4, .sublayer = OUR_SUBLAYER,
                    .weight = { 4, { .p = HIGHEST } }, .nconditions = 2, .conditions = when,
                    .action = 0x1002,                                   /* permit */
                    .flags = 8 };                                       /* a hard one. Without it every call returns 0 and connect still gives 10013 */
    r = filter_add(e, &f, 0, id);
    ihu_log(L"[permit] firewall opened for port %u: %x (0 is good)", (unsigned)port, (unsigned)r);
  }
  engine = e;
}
