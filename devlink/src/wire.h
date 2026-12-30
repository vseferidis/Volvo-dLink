/* wire.h - the signed connection to the Mac (wire.c), and how the unit lets it out (permit.c)
 *
 * The car connects, the Mac listens. Both know one secret of 32 bytes, made on the Mac and packed into this app.
 *
 *   car -> Mac   "SDL1", 16 random bytes C
 *   Mac -> car   16 random bytes M, HMAC(secret, "mac" C M)
 *   car -> Mac   HMAC(secret, "car" C M)
 *   then frames  type (1 byte), length (4, big endian), the bytes, HMAC(key, number (4) type length bytes)
 *
 * key is HMAC(secret, "c2m" C M) for what the car sends and HMAC(secret, "m2c" C M) for what the Mac sends. number counts the
 * frames of that direction from 0. So nothing can be made up, changed, left out or played again. It is signed, NOT encrypted. */
#pragma once
#include "ihu_ws2.h"

#define FRAME_MAX 32768

typedef struct { SOCKET s; BYTE out[32], in[32]; unsigned nout, nin; int error; } wire;

/* 0, or the step that failed. w->error is then a Winsock error, or 0 */
const wchar_t *wire_open(wire *w, const BYTE secret[32], unsigned ip, int port);
int wire_send(wire *w, int type, const void *p, unsigned n);          /* 1: sent */
int wire_waiting(wire *w, int ms);                                   /* 1: something has come */
int wire_recv(wire *w, BYTE *to, unsigned *n);                       /* the type of the frame, at most FRAME_MAX bytes; 0: broken off or not genuine */
void wire_close(wire *w);

void sha_begin(void *ctx);                                           /* SHA-256, ctx: SHA_CTX bytes */
void sha_add(void *ctx, const void *p, unsigned n);
void sha_end(void *ctx, BYTE out[32]);
#define SHA_CTX 256

void permit_firewall(int port);                                      /* any thread */
void permit_ask(const char *address);                                /* main thread: "http://192.168.1.20:8017/" */
void permit_return(void);                                            /* main thread */
