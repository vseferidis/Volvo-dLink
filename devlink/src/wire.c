/* wire.c - the signed connection to the Mac: see wire.h. The cryptography is BearSSL's. */
#include "wire.h"
#include <bearssl.h>

static void put32(BYTE *p, unsigned v) { p[0] = (BYTE)(v >> 24); p[1] = (BYTE)(v >> 16); p[2] = (BYTE)(v >> 8); p[3] = (BYTE)v; }
static unsigned get32(const BYTE *p) { return (unsigned)p[0] << 24 | (unsigned)p[1] << 16 | (unsigned)p[2] << 8 | p[3]; }

_Static_assert(sizeof(br_sha256_context) <= SHA_CTX, "SHA_CTX");
void sha_begin(void *c) { br_sha256_init(c); }
void sha_add(void *c, const void *p, unsigned n) { br_sha256_update(c, p, n); }
void sha_end(void *c, BYTE out[32]) { br_sha256_out(c, out); }

static void hmac(BYTE out[32], const BYTE key[32], const void *a, unsigned na, const void *b, unsigned nb)
{
  br_hmac_key_context k;
  br_hmac_context h;
  br_hmac_key_init(&k, &br_sha256_vtable, key, 32);
  br_hmac_init(&h, &k, 0);
  br_hmac_update(&h, a, na);
  br_hmac_update(&h, b, nb);
  br_hmac_out(&h, out);
}

static int same(const BYTE *a, const BYTE *b)      /* takes the same time wherever they differ */
{
  unsigned d = 0;
  for (int i = 0; i < 32; i++) d |= a[i] ^ b[i];
  return !d;
}

/* 1 ready, 0 not in time, -1 error. The socket never blocks, so a Mac that is gone cannot hold the thread. */
static int ready(SOCKET s, int writing, int ms)
{
  fd_set set = { 1, { s } }, bad = { 1, { s } };
  struct timeval t = { ms / 1000, ms % 1000 * 1000 };
  int k = select(0, writing ? 0 : &set, writing ? &set : 0, &bad, &t);
  if (k <= 0) return k;
  return bad.fd_count && !set.fd_count ? -1 : 1;
}

static int send_all(wire *w, const void *p, unsigned n)
{
  const char *b = p;
  while (n) {
    int k = send(w->s, b, (int)n, 0);
    if (k > 0) { b += k; n -= (unsigned)k; continue; }
    w->error = WSAGetLastError();
    if (w->error != 10035 || ready(w->s, 1, 10000) <= 0) return 0;      /* 10035: would block */
  }
  return 1;
}

static int recv_all(wire *w, void *p, unsigned n)
{
  char *b = p;
  while (n) {
    int k = recv(w->s, b, (int)n, 0);
    if (k > 0) { b += k; n -= (unsigned)k; continue; }
    w->error = k ? WSAGetLastError() : 0;
    if (!k || w->error != 10035 || ready(w->s, 0, 10000) <= 0) return 0;
  }
  return 1;
}

static const wchar_t *hello(wire *w, const BYTE secret[32])
{
  BYTE say[20], both[35], answer[48], sign[32];
  memcpy(say, "SDL1", 4);
  if (!CeGenRandom(16, say + 4)) return L"No random numbers";
  if (!send_all(w, say, 20) || !recv_all(w, answer, 48)) return L"The Mac did not answer";
  memcpy(both + 3, say + 4, 16);
  memcpy(both + 19, answer, 16);
  memcpy(both, "mac", 3); hmac(sign, secret, both, 35, 0, 0);
  if (!same(sign, answer + 16)) { w->error = 0; return L"This is not the Mac that made this app"; }
  memcpy(both, "car", 3); hmac(sign, secret, both, 35, 0, 0);
  if (!send_all(w, sign, 32)) return L"The Mac did not answer";
  memcpy(both, "c2m", 3); hmac(w->out, secret, both, 35, 0, 0);
  memcpy(both, "m2c", 3); hmac(w->in, secret, both, 35, 0, 0);
  return 0;
}

const wchar_t *wire_open(wire *w, const BYTE secret[32], unsigned ip, int port)
{
  static BYTE winsock[1024];
  struct sockaddr_in to = { .sin_family = 2, .sin_port = (unsigned short)((port >> 8 & 255) | (port & 255) << 8) };
  unsigned long on = 1;
  const wchar_t *failed;
  memset(w, 0, sizeof *w);
  WSAStartup(0x0202, winsock);
  put32((BYTE *)&to.sin_addr, ip);
  w->s = socket(2, 1, 6);
  if (w->s == ~0u) { w->error = WSAGetLastError(); return L"No socket"; }
  ioctlsocket(w->s, (long)0x8004667E, &on);        /* FIONBIO */
  if (connect(w->s, &to, sizeof to)) {
    w->error = WSAGetLastError();
    if (w->error == 10035) {
      int e = 0, n = sizeof e, k = ready(w->s, 1, 4000);
      if (k) getsockopt(w->s, 0xffff, 0x1007, (char *)&e, &n);          /* SO_ERROR */
      w->error = !k ? 10060 : k < 0 && !e ? 10061 : e;
    }
    if (w->error) { failed = L"Not connected"; goto bad; }
  }
  failed = hello(w, secret);
  if (!failed) return 0;
bad:
  closesocket(w->s);
  w->s = ~0u;
  return failed;
}

int wire_send(wire *w, int type, const void *p, unsigned n)
{
  BYTE head[9], sign[32];
  put32(head, w->nout++);
  head[4] = (BYTE)type;
  put32(head + 5, n);
  hmac(sign, w->out, head, 9, p, n);
  return send_all(w, head + 4, 5) && send_all(w, p, n) && send_all(w, sign, 32);
}

int wire_waiting(wire *w, int ms) { return ready(w->s, 0, ms); }

int wire_recv(wire *w, BYTE *to, unsigned *n)
{
  BYTE head[9], sign[32], got[32];
  put32(head, w->nin++);
  if (!recv_all(w, head + 4, 5)) return 0;
  *n = get32(head + 5);
  if (*n > FRAME_MAX) return 0;                    /* checked before the signature: nothing is written past the end */
  if (!recv_all(w, to, *n) || !recv_all(w, got, 32)) return 0;
  hmac(sign, w->in, head, 9, to, *n);
  return same(sign, got) ? head[4] : 0;
}

void wire_close(wire *w) { if (w->s != ~0u) closesocket(w->s); w->s = ~0u; }
