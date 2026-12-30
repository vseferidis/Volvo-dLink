/* link.c - Dev Link: keeps a connection to `sensus dev` on the Mac, installs the builds it sends, sends back the apps' logs.
 *
 * Everything runs only while this app is open: it has no service. Frames, after the greeting in wire.h:
 *   car -> Mac   H  text        what this is
 *                R  code text   0: installed, 1: go on and send it, 2: no, and why
 *                P  text        what it is doing
 *                L  id(4) new(1) text    a piece of an app's log; new: the app was started again
 *                .              still here
 *   Mac -> car   O  id(4) version(4) size(4) sha256(32) name    a build is there
 *                D  bytes       the package, a zip
 *                .              still here */
#include "app.h"
#include "wire.h"
#include "install.h"

#define OWN_ID 0xE8
#define HOMEBREW_ID 0xC1
#define SIZE_MAX_ZIP (64u << 20)
#define APPS 8

/* ---- shared by the screen and the thread, under one mutex ---- */
static HANDLE g_mutex;
static wchar_t g_status[96], g_detail[200], g_last[160], g_address[40], g_shown[40];      /* g_address: typed in, "" for none */
static int g_online, g_percent = -1, g_paused, g_changed = 1, g_retry;
static volatile int g_register;                    /* 0 no, 1 the thread asks for it, 2 done, 3 to be given back */
static char g_register_address[48];

static void lock(void) { WaitForSingleObject(g_mutex, INFINITE); }
static void unlock(void) { ReleaseMutex(g_mutex); }
static void copy(wchar_t *to, const wchar_t *from, int cap) { int i = 0; for (; from[i] && i < cap - 1; i++) to[i] = from[i]; to[i] = 0; }
static int equal(const wchar_t *a, const wchar_t *b) { while (*a && *a == *b) a++, b++; return *a == *b; }

static void show(const wchar_t *status, const wchar_t *detail, int online, int percent)
{
  lock();
  if (!equal(g_status, status) || !equal(g_detail, detail)) ihu_log(L"[link] %s. %s", status, detail);
  copy(g_status, status, 96); copy(g_detail, detail, 200);
  g_online = online; g_percent = percent; g_changed = 1;
  unlock();
}

/* ---- the thread ---- */
static wire g_wire;
static BYTE g_secret[32], g_in[FRAME_MAX], g_out[FRAME_MAX];
static unsigned g_known[8];                        /* the Mac's addresses when this app was built */
static int g_nknown, g_port;
static unsigned g_apps[APPS];                      /* apps that came this way: only their logs are sent */
static struct { unsigned at; BYTE first[32]; } g_log[APPS + 1];
static DWORD g_heard, g_spoke;

static unsigned get32(const BYTE *p) { return (unsigned)p[0] << 24 | (unsigned)p[1] << 16 | (unsigned)p[2] << 8 | p[3]; }
static void put32(BYTE *p, unsigned v) { p[0] = (BYTE)(v >> 24); p[1] = (BYTE)(v >> 16); p[2] = (BYTE)(v >> 8); p[3] = (BYTE)v; }

static int send_text(int type, int code, const wchar_t *s)      /* code < 0: none */
{
  BYTE b[600];
  int at = 0, n;
  if (code >= 0) b[at++] = (BYTE)code;
  n = WideCharToMultiByte(65001, 0, s, -1, (char *)b + at, (int)sizeof b - at, 0, 0);
  g_spoke = GetTickCount();
  return wire_send(&g_wire, type, b, (unsigned)(at + (n > 0 ? n - 1 : 0)));
}

/* "192.168.1.20" -> 0xC0A80114; 0 unless it is an address of a home network */
static unsigned parse_ip(const wchar_t *s)
{
  unsigned ip = 0;
  for (int i = 0; i < 4; i++) {
    unsigned v = 0, digits = 0;
    for (; *s >= '0' && *s <= '9'; s++, digits++) v = v * 10 + *s - '0';
    if (!digits || digits > 3 || v > 255 || *s != (i < 3 ? '.' : 0)) return 0;
    if (i < 3) s++;
    ip = ip << 8 | v;
  }
  return ip >> 24 == 10 || ip >> 20 == 0xAC1 || ip >> 16 == 0xC0A8 || ip >> 16 == 0xA9FE ? ip : 0;
}

static void own_path(wchar_t *to, const wchar_t *file) { wsprintfW(to, L"%sdata\\%s", g_base, file); }

static int write_file(const wchar_t *file, const void *p, unsigned n)
{
  wchar_t path[320];
  DWORD put = 0;
  HANDLE h;
  own_path(path, file);
  h = CreateFileW(path, GENERIC_WRITE, 0, 0, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, 0);
  if (h == INVALID_HANDLE_VALUE) return 0;
  WriteFile(h, p, n, &put, 0);
  FlushFileBuffers(h);
  CloseHandle(h);
  return put == n;
}

static void remember(unsigned id)
{
  int i = 0;
  while (i < APPS - 1 && g_apps[i] != id) i++;
  if (!i && g_apps[0] == id) return;                         /* its log goes on from where it was */
  for (; i > 0; i--) { g_apps[i] = g_apps[i - 1]; g_log[i] = g_log[i - 1]; }
  g_apps[0] = id;
  memset(&g_log[0], 0, sizeof g_log[0]);
  write_file(L"apps", g_apps, sizeof g_apps);
}

/* what has been added to one app's log since the last time. 0: the connection is gone */
static int send_log(int i)
{
  unsigned id = i < APPS ? g_apps[i] : OWN_ID, size, n;
  wchar_t path[96];
  BYTE first[32];
  DWORD got = 0;
  HANDLE h;
  int again = 0, ok = 1;
  if (!id) return 1;
  wsprintfW(path, L"\\HDD3\\Qt\\0x000000%x%x\\data\\view.log", id >> 4 & 15, id & 15);
  h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, 0, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, 0);
  if (h == INVALID_HANDLE_VALUE) return 1;
  size = GetFileSize(h, 0);
  memset(first, 0, sizeof first);
  ReadFile(h, first, sizeof first, &got, 0);
  if (got == sizeof first && (memcmp(first, g_log[i].first, sizeof first) || size < g_log[i].at)) {      /* its first line has the time of its start */
    memcpy(g_log[i].first, first, sizeof first);
    g_log[i].at = size > 65536 ? size - 65536 : 0;
    again = 1;
  }
  if (got == sizeof first && size > g_log[i].at) {
    n = size - g_log[i].at > 16384 ? 16384 : size - g_log[i].at;
    SetFilePointer(h, (LONG)g_log[i].at, 0, FILE_BEGIN);
    put32(g_out, id);
    g_out[4] = (BYTE)again;
    if (ReadFile(h, g_out + 5, n, &got, 0) && got) {
      ok = wire_send(&g_wire, 'L', g_out, got + 5);
      g_spoke = GetTickCount();
      if (ok) g_log[i].at += got;
    }
  }
  CloseHandle(h);
  return ok;
}

static int g_installing_ticks;
static wchar_t g_installing[80];
static int pulse(const wchar_t *step)
{
  show(step, g_installing, 1, -1);
  return g_installing_ticks++ % 4 || send_text('P', -1, step);
}

/* why this build must not go in, or 0 */
static const wchar_t *refuse(unsigned id, unsigned size, const wchar_t *name)
{
  wchar_t have[64];
  unsigned version;
  if (id < 0x50 || id > 0xFF) return L"the PackageID has to be from 0x50 to 0xFF";
  if (id == OWN_ID) return L"Dev Link cannot replace itself. Use a USB stick for that";
  if (id == HOMEBREW_ID) return L"that is the PackageID of Homebrew";
  if (!size || size > SIZE_MAX_ZIP) return L"the package is empty or larger than 64 MB";
  if (installed(id, have, &version) && !equal(have, name)) return L"another app in the car has this PackageID. Take a new one in app.conf";
  return 0;
}

/* a build is offered. 0: the connection is gone */
static int take(const BYTE *p, unsigned n)
{
  static BYTE sha[SHA_CTX];
  wchar_t path[320], file[24], text[160], name[64];
  BYTE want[32], is[32];
  unsigned id, version, size, have = 0, len;
  const wchar_t *failed;
  HANDLE h;
  DWORD put;
  if (n < 45 || n > 44 + 63) return 0;
  id = get32(p); version = get32(p + 4); size = get32(p + 8);
  memcpy(want, p + 12, 32);
  len = n - 44;
  { char u[64]; memcpy(u, p + 44, len); u[len] = 0; if (!MultiByteToWideChar(65001, 0, u, -1, name, 64)) return 0; }
  failed = refuse(id, size, name);
  if (failed) { show(L"Not installed", failed, 1, -1); return send_text('R', 2, failed); }
  wsprintfW(file, L"0x000000%x%x.zip", id >> 4 & 15, id & 15);
  own_path(path, file);
  h = CreateFileW(path, GENERIC_WRITE, 0, 0, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, 0);
  if (h == INVALID_HANDLE_VALUE) return send_text('R', 2, L"the unit cannot write the package");
  copy(g_installing, name, 64);
  if (!send_text('R', 1, L"")) goto gone;
  sha_begin(sha);
  while (have < size) {
    int type;
    if (!wire_waiting(&g_wire, 15000) || !(type = wire_recv(&g_wire, g_in, &len))) goto gone;
    g_heard = GetTickCount();
    if (type != 'D') continue;
    if (len > size - have) goto gone;
    if (!WriteFile(h, g_in, len, &put, 0) || put != len) { CloseHandle(h); DeleteFileW(path); send_text('R', 2, L"the unit's disk is full"); return 0; }
    sha_add(sha, g_in, len);
    have += len;
    show(L"Receiving", name, 1, (int)(have / (size / 100 + 1)));
  }
  FlushFileBuffers(h);
  CloseHandle(h);
  sha_end(sha, is);
  if (memcmp(is, want, 32)) { DeleteFileW(path); show(L"Not installed", L"The package arrived damaged", 1, -1); return send_text('R', 2, L"the package arrived damaged"); }
  g_installing_ticks = 0;
  failed = install(id, version, path, pulse);
  g_heard = GetTickCount();
  if (failed) { show(L"Not installed", failed, 1, -1); return send_text('R', 2, failed); }
  remember(id);
  wsprintfW(text, L"%s, build %d", name, (int)version);
  lock(); copy(g_last, text, 160); unlock();
  show(L"Installed", L"Open the app from the car's menu", 1, -1);
  return send_text('R', 0, text);
gone:
  CloseHandle(h);
  DeleteFileW(path);
  return 0;
}

/* until the connection ends */
static void session(void)
{
  DWORD logs = 0;
  unsigned n;
  g_heard = g_spoke = GetTickCount();
  if (!send_text('H', -1, L"Dev Link 1")) return;
  show(L"Connected", L"Waiting for a build from the Mac", 1, -1);
  while (!g_paused && !g_retry) {
    int come = wire_waiting(&g_wire, 300);
    DWORD now;
    if (come < 0) return;
    if (come) {
      int type = wire_recv(&g_wire, g_in, &n);
      if (!type) return;
      g_heard = GetTickCount();
      if (type == 'O' && !take(g_in, n)) return;
    }
    now = GetTickCount();
    if (now - logs > 1000) {
      for (int i = 0; i <= APPS; i++) if (!send_log(i)) return;
      logs = now;
    }
    if (now - g_spoke > 5000) { g_spoke = now; if (!wire_send(&g_wire, '.', "", 0)) return; }
    if ((int)(GetTickCount() - g_heard) > 20000) return;
  }
}

static int try_address(unsigned ip)
{
  wchar_t text[40], detail[200];
  const wchar_t *failed;
  wsprintfW(text, L"%d.%d.%d.%d", (int)(ip >> 24), (int)(ip >> 16 & 255), (int)(ip >> 8 & 255), (int)(ip & 255));
  lock(); copy(g_shown, text, 40); g_changed = 1; unlock();
  failed = wire_open(&g_wire, g_secret, ip, g_port);
  if (failed && g_wire.error == 10013 && !g_register) {                 /* the firewall: the other way as well */
    wchar_t url[48];
    int i = 0;
    wsprintfW(url, L"http://%s:%d/", text, g_port);
    do g_register_address[i] = (char)url[i]; while (url[i++]);
    ihu_log(L"[link] refused by the unit's firewall (10013): registering the Mac with the unit's framework");
    g_register = 1;
    for (i = 0; i < 40 && g_register == 1; i++) Sleep(100);
    Sleep(2000);                                                        /* it never answers: 2 seconds of silence mean yes */
    failed = wire_open(&g_wire, g_secret, ip, g_port);
  }
  if (failed) {
    wsprintfW(detail, g_wire.error ? L"%s: %s, error %d%s" : L"%s: %s", text, failed, g_wire.error, g_wire.error == 10013 ? L" (the unit's firewall)" : L"");
    show(L"Looking for the Mac", detail, 0, -1);
  } else {
    ihu_log(L"[link] connected to %s%s", text, g_register ? L", registered with the framework" : L"");
    session();
    wire_close(&g_wire);
    show(L"Looking for the Mac", L"The connection ended", 0, -1);
  }
  if (g_register) { g_register = 3; for (int i = 0; i < 40 && g_register; i++) Sleep(100); }
  return !failed;
}

static DWORD link_thread(void *arg)
{
  permit_firewall(g_port);
  for (;;) {
    unsigned typed;
    int done = 0;
    if (g_paused) { show(L"Paused", L"Nothing can be installed", 0, -1); while (g_paused) Sleep(300); }
    g_retry = 0;
    lock(); typed = parse_ip(g_address); unlock();
    show(L"Looking for the Mac", L"Run  ./sensus dev  on it, in the same Wi-Fi", 0, -1);
    if (typed) done = try_address(typed);
    for (int i = 0; i < g_nknown && !done && !g_paused && !g_retry; i++) if (g_known[i] != typed) done = try_address(g_known[i]);
    for (int i = 0; i < 10 && !g_retry && !g_paused; i++) Sleep(300);
  }
}

/* ---- the screen's side ---- */

static int hex(int c) { return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1; }

/* link.conf, made by `sensus link`: the secret (64 hex digits), the port, then an address in each line */
static int read_conf(void)
{
  wchar_t path[320], line[24];
  DWORD n;
  char *c, *p;
  wsprintfW(path, L"%sapp\\link.conf", g_base);
  p = c = ihu_read_file(path, &n);
  if (!c || n < 66) return 0;
  for (int i = 0; i < 32; i++, p += 2) {
    if (hex(p[0]) < 0 || hex(p[1]) < 0) return 0;
    g_secret[i] = (BYTE)(hex(p[0]) << 4 | hex(p[1]));
  }
  for (p++; *p >= '0' && *p <= '9'; p++) g_port = g_port * 10 + *p - '0';
  while (*p && g_nknown < 8) {
    int k = 0;
    for (p++; *p > ' ' && k < 23; p++) line[k++] = (wchar_t)*p;
    line[k] = 0;
    if ((g_known[g_nknown] = parse_ip(line))) g_nknown++;
  }
  ihu_free(c);
  return g_port > 0 && g_port < 65536;
}

void app_start(void)
{
  wchar_t path[320];
  DWORD n, id;
  BYTE *b;
  HANDLE t;
  g_mutex = CreateMutexW(0, 0, 0);
  if (!read_conf()) { show(L"This app is not complete", L"Make it anew on the Mac:  ./sensus link", 0, -1); return; }
  own_path(path, L"address");
  b = ihu_read_file(path, &n);
  if (b) { copy(g_address, (wchar_t *)b, 40); ihu_free(b); }
  own_path(path, L"apps");
  b = ihu_read_file(path, &n);
  if (b && n == sizeof g_apps) memcpy(g_apps, b, n);
  ihu_free(b);
  t = CreateThread(0, 0x20000 /* 128 kB */, link_thread, 0, 0x10000 /* the size is a reservation */, &id);
  if (t) CloseHandle(t);
}

void app_tick(void)
{
  if (g_register == 1) { permit_ask(g_register_address); g_register = 2; }
  if (g_register == 3) { permit_return(); g_register = 0; }
  lock();
  if (g_changed) {
    g_changed = 0;
    ui_text("status", g_status);
    ui_text("detail", g_detail);
    ui_text("last", g_last);
    ui_text("address", g_shown);
    ui_number("online", g_online);
    ui_number("percent", g_percent);
    ui_number("paused", g_paused);
  }
  unlock();
}

void app_command(const wchar_t *what, const wchar_t *value)
{
  if (equal(what, L"pause")) { lock(); g_paused = !g_paused; g_changed = 1; unlock(); }
  if (equal(what, L"address")) {
    if (*value && !parse_ip(value)) { ui_text("wrong", L"That is no address in a home network"); return; }
    lock(); copy(g_address, value, 40); g_retry = 1; unlock();
    write_file(L"address", value, (unsigned)ihu_wcslen(value) * 2);
    ui_text("wrong", L"");
  }
}
