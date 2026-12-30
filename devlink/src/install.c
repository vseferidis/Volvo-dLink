/* install.c - an app is put on the unit by QtArbiter, the unit's own app manager, so no restart is needed.
 *
 * The request is IPI_QtArbiter::NotifyInstall in IPILib.dll. How it works was found out and written down by aaayd
 * (github.com/aaayd/SPAppstore, docs/qtarbiter.md); this code was written from that description. QtArbiter never answers.
 * What happened is seen on the drives:
 *   \HDD7\Qt\<id> appears          it has started
 *   that is gone, and the zip too  done, if the manifest then has the new version
 *   that is gone, the zip is not   it failed, and the old version is back
 *   nothing for 20 seconds         it does not want to */
#include "install.h"

typedef struct { unsigned word[2]; } nstring;                            /* NString of NStandardLib.dll */
typedef struct { nstring id, path; } install_info;                      /* handed over by address; the function called destroys it */
typedef struct { int (*notify)(int type, install_info *); int type; install_info info; volatile int result; } request;

static DWORD request_thread(void *arg) { request *r = arg; r->result = r->notify(r->type, &r->info); return 0; }

/* 0: taken */
static const wchar_t *ask(int type, const wchar_t *id, const wchar_t *path)
{
  static void *(*make_text)(void *self, const wchar_t *);
  static int (*notify)(int, install_info *);
  static unsigned interface_memory[512];                                 /* 0x600 bytes are said to be enough */
  static int hangs;
  HANDLE thread;
  DWORD tid;
  request *r;
  int result;
  if (hangs) return L"An earlier request to the unit never came back. Restart the unit";
  if (!notify) {
    HANDLE std = LoadLibraryW(L"NStandardLib.dll"), ipi = LoadLibraryW(L"IPILib.dll");
    void *(*instance)(void);
    void (*construct)(void *);
    void *n;
    if (!std || !ipi) return L"The unit has no IPILib.dll";
    make_text = GetProcAddressW(std, L"??0NString@@QAA@PB_W@Z");
    n = GetProcAddressW(ipi, L"?NotifyInstall@IPI_QtArbiter@@SA?AW4IPI_RESULT@@W4IPI_QTARBITER_INSTALL_TYPE@@UIPI_QTARBITER_INSTALL_INFO@@@Z");
    instance = GetProcAddressW(ipi, L"?GetInstance@IPI_ExternalInterface@@KAPAV1@XZ");
    construct = GetProcAddressW(ipi, L"??_FIPI_ExternalInterface@@QAAXXZ");
    if (!make_text || !n || !instance || !construct) return L"IPILib.dll lacks a function";
    if (!instance()) construct(interface_memory);                       /* there has to be one in the process */
    if (!instance()) return L"IPILib.dll gives no interface";
    notify = n;
  }
  r = ihu_alloc(sizeof *r);
  if (!r) return L"No memory";
  r->notify = notify; r->type = type; r->result = -1;
  make_text(&r->info.id, id);
  make_text(&r->info.path, path);
  thread = CreateThread(0, 0, request_thread, r, 0, &tid);              /* the call can hang */
  if (!thread) { ihu_free(r); return L"No thread"; }
  if (WaitForSingleObject(thread, 15000) != WAIT_OBJECT_0) { hangs = 1; CloseHandle(thread); return L"The unit's app manager did not react"; }
  CloseHandle(thread);
  result = r->result;
  ihu_free(r);
  ihu_log(L"[install] NotifyInstall(%d, %s): %d (0 is good)", type, id, result);
  return result ? L"The unit's app manager refused the request" : 0;
}

/* the text after   key = "   in a manifest; numbers have no quotes */
static int manifest_value(const wchar_t *m, const wchar_t *key, wchar_t *out, int cap)
{
  for (int start = 1; *m; m++) {
    const wchar_t *a = m, *k = key;
    int n = 0;
    if (start) while (*k && *a == *k) a++, k++;
    if (start && !*k && (*a == ' ' || *a == '\t' || *a == '=')) {
      while (*a == ' ' || *a == '\t' || *a == '=' || *a == '"') a++;
      while (*a && *a != '"' && *a != '\r' && *a != '\n' && n < cap - 1) out[n++] = *a++;
      out[n] = 0;
      return 1;
    }
    start = *m == '\n' || *m == 0xFEFF;
  }
  return 0;
}

static void hex8(wchar_t *to, unsigned id)                               /* "0x000000E9", as the unit names its folders */
{
  *to++ = '0'; *to++ = 'x';
  for (int i = 28; i >= 0; i -= 4) *to++ = L"0123456789ABCDEF"[id >> i & 15];
  *to = 0;
}

int installed(unsigned id, wchar_t name[64], unsigned *version)
{
  wchar_t path[96], text[11], number[16];
  wchar_t *m;
  DWORD n;
  hex8(text, id);
  name[0] = 0; *version = 0;
  wsprintfW(path, L"\\HDD3\\Qt\\%s\\app\\ManifestFile.ini", text);
  m = ihu_read_file(path, &n);                                           /* UTF-16; ihu_read_file ends it with a zero */
  if (!m) return 0;
  manifest_value(m, L"ApplicationName", name, 64);
  if (manifest_value(m, L"ApplicationVersion", number, 16)) for (int i = 0; number[i] >= '0' && number[i] <= '9'; i++) *version = *version * 10 + number[i] - '0';
  ihu_free(m);
  return 1;
}

const wchar_t *install(unsigned id, unsigned version, const wchar_t *zip, int (*pulse)(const wchar_t *))
{
  wchar_t text[11], unpack[48], data[48], name[64];
  const wchar_t *failed;
  unsigned have;
  DWORD start, gone = 0;
  int update = installed(id, name, &have), begun = 0;
  hex8(text, id);
  wsprintfW(unpack, L"\\HDD7\\Qt\\%s", text);
  if (ihu_file_exists(unpack)) { failed = L"The unit is still busy with this app"; goto out; }
  if (update) { wsprintfW(data, L"\\HDD3\\Qt\\%s\\data", text); CreateDirectoryW(data, 0); }      /* QtArbiter expects it */
  failed = ask(!update, text, zip);                                      /* 0: a new version, 1: a new app */
  if (failed) goto out;
  for (start = GetTickCount(); ; Sleep(250)) {
    int busy = ihu_file_exists(unpack), there = ihu_file_exists(zip);
    DWORD now = GetTickCount();
    if (busy) { begun = 1; gone = 0; }
    else if (begun || !there) {
      if (!gone) gone = now | 1;
      if (!there && installed(id, name, &have) && have == version) return 0;
      if (now - gone > 8000) { failed = L"The unit could not install it and kept what was there"; goto out; }
    } else if (now - start > 20000) { failed = L"The unit's app manager did not start. Close the app that is being replaced, then try again"; goto out; }
    if (now - start > 180000) { failed = L"Not finished after three minutes. Restart the unit"; goto out; }
    if (!pulse(busy ? L"Installing" : L"Waiting for the unit")) { failed = L"The connection broke off while the unit was installing"; goto out; }
  }
out:
  DeleteFileW(zip);
  return failed;
}
