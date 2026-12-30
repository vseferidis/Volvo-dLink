# beside the SDK's spec/coredll.spec. In the firmware of the IHU 3.0 and of the 3.2.
@dll COREDLL.dll
int WideCharToMultiByte(UINT cp, DWORD flags, LPCWSTR s, int n, char *out, int outn, const char *def, BOOL *used);
BOOL CeGenRandom(DWORD n, BYTE *to);
