// unix-exec.exe: runs the Linux program it is named after, as a Windows
// process that lasts as long as it does and relays its input and output.
//
// Linked into the prefix as C:\windows\system32\ssh.exe, it runs the Linux
// `ssh` (found on the Linux PATH) with the same arguments, for the app's
// ssh:// hosts. Wine can start a Linux program directly, but that gives the
// caller no process handle to wait on, and Wine can't hand the program a
// Windows pipe (only files and consoles), so its output would be lost.
//
// So this listens on a Unix socket in $XDG_RUNTIME_DIR, starts
// unix-exec-helper (HELPER), which connects to it and runs the program with
// the socket as its standard input and output, and copies standard input to
// the socket and the socket to standard output. It exits with the program's
// exit status. The program's standard error is Wine's own (the launcher's
// log).

#include <winsock2.h>
#include <windows.h>
#include <shellapi.h>
#include <stdio.h>
#include <stdlib.h>

#ifndef HELPER
#error "build with -DHELPER='\"/path/to/unix-exec-helper\"'"
#endif

#define BUF_SIZE 65536

typedef struct {
	ADDRESS_FAMILY sun_family;
	char sun_path[108];
} sockaddr_unix;

typedef NTSTATUS(WINAPI *spawnvp_fn)(char *const argv[], int wait);
typedef WCHAR *(CDECL *dos_name_fn)(const char *);

static spawnvp_fn spawnvp;
static char **child_argv;
static int child_status = 127;
static SOCKET conn = INVALID_SOCKET;

static char *utf8(const WCHAR *s)
{
	int len = WideCharToMultiByte(CP_UTF8, 0, s, -1, NULL, 0, NULL, NULL);
	char *out = len ? malloc(len) : NULL;
	if (out) WideCharToMultiByte(CP_UTF8, 0, s, -1, out, len, NULL, NULL);
	return out;
}

// Runs the helper and waits for it.
static DWORD WINAPI run_child(void *arg)
{
	NTSTATUS status = spawnvp(child_argv, TRUE);
	if ((ULONG)status > 255) {
		fprintf(stderr, "unix-exec: couldn't run %s (status %#lx)\n", HELPER,
			(unsigned long)status);
		child_status = 127;
	} else {
		child_status = (int)status;
	}
	return 0;
}

static BOOL send_all(const char *buf, int len)
{
	while (len > 0) {
		int n = send(conn, buf, len, 0);
		if (n <= 0) return FALSE;
		buf += n;
		len -= n;
	}
	return TRUE;
}

// Standard input to the socket; at its end, the program's input ends too.
static DWORD WINAPI copy_stdin(void *arg)
{
	HANDLE in = GetStdHandle(STD_INPUT_HANDLE);
	static char buf[BUF_SIZE];
	DWORD n;
	while (ReadFile(in, buf, sizeof buf, &n, NULL) && n)
		if (!send_all(buf, (int)n)) break;
	shutdown(conn, SD_SEND);
	return 0;
}

int main(void)
{
	spawnvp = (spawnvp_fn)(void *)GetProcAddress(
		GetModuleHandleW(L"ntdll.dll"), "__wine_unix_spawnvp");
	dos_name_fn dos_name = (dos_name_fn)(void *)GetProcAddress(
		GetModuleHandleW(L"kernel32.dll"), "wine_get_dos_file_name");
	if (!spawnvp || !dos_name) {
		fprintf(stderr, "unix-exec: needs Wine\n");
		return 127;
	}

	// The program's name: this file's name without its directory or .exe.
	WCHAR self[MAX_PATH];
	DWORD len = GetModuleFileNameW(NULL, self, MAX_PATH);
	if (!len || len == MAX_PATH) return 127;
	WCHAR *name = self;
	for (WCHAR *p = self; *p; p++)
		if (*p == L'\\' || *p == L'/') name = p + 1;
	WCHAR *dot = wcsrchr(name, L'.');
	if (dot && !_wcsicmp(dot, L".exe")) *dot = 0;

	// The socket, in the user's private runtime directory.
	char dir[256], unix_path[108];
	DWORD dlen = GetEnvironmentVariableA("XDG_RUNTIME_DIR", dir, sizeof dir);
	if (!dlen || dlen >= sizeof dir) strcpy(dir, "/tmp");
	if (snprintf(unix_path, sizeof unix_path, "%s/rex-unix-exec-%lu-%lu.sock", dir,
		    (unsigned long)GetCurrentProcessId(),
		    (unsigned long)GetTickCount()) >= (int)sizeof unix_path) {
		fprintf(stderr, "unix-exec: socket path too long\n");
		return 127;
	}
	WCHAR *win_path = dos_name(unix_path);
	char *win_path8 = win_path ? utf8(win_path) : NULL;
	if (!win_path8 || strlen(win_path8) >= sizeof(((sockaddr_unix *)0)->sun_path)) {
		fprintf(stderr, "unix-exec: no usable path for %s\n", unix_path);
		return 127;
	}

	WSADATA wsa;
	if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) return 127;
	SOCKET listener = socket(AF_UNIX, SOCK_STREAM, 0);
	sockaddr_unix addr = {AF_UNIX, {0}};
	strcpy(addr.sun_path, win_path8);
	DeleteFileW(win_path);
	if (listener == INVALID_SOCKET || bind(listener, (struct sockaddr *)&addr, sizeof addr) ||
		listen(listener, 1)) {
		fprintf(stderr, "unix-exec: can't listen on %s (error %d)\n", unix_path,
			WSAGetLastError());
		return 127;
	}

	// The helper's arguments: the socket, the program, then ours.
	int argc;
	WCHAR **wargv = CommandLineToArgvW(GetCommandLineW(), &argc);
	if (!wargv) return 127;
	child_argv = calloc(argc + 3, sizeof(*child_argv));
	if (!child_argv) return 127;
	child_argv[0] = HELPER;
	child_argv[1] = unix_path;
	child_argv[2] = utf8(name);
	for (int i = 1; i < argc; i++) child_argv[i + 2] = utf8(wargv[i]);
	for (int i = 2; i < argc + 2; i++)
		if (!child_argv[i]) return 127;

	HANDLE child = CreateThread(NULL, 0, run_child, NULL, 0, NULL);
	if (!child) return 127;

	// Wait for the helper to connect, unless it exits first.
	for (;;) {
		fd_set set;
		FD_ZERO(&set);
		FD_SET(listener, &set);
		struct timeval tv = {0, 100000};
		if (select(0, &set, NULL, NULL, &tv) > 0) {
			conn = accept(listener, NULL, NULL);
			break;
		}
		if (WaitForSingleObject(child, 0) == WAIT_OBJECT_0) break;
	}
	closesocket(listener);
	DeleteFileW(win_path);

	if (conn != INVALID_SOCKET) {
		CloseHandle(CreateThread(NULL, 0, copy_stdin, NULL, 0, NULL));
		HANDLE out = GetStdHandle(STD_OUTPUT_HANDLE);
		static char buf[BUF_SIZE];
		int n;
		DWORD written;
		while ((n = recv(conn, buf, sizeof buf, 0)) > 0) {
			char *p = buf;
			while (n > 0 && WriteFile(out, p, (DWORD)n, &written, NULL) && written) {
				p += written;
				n -= (int)written;
			}
			if (n > 0) break;
		}
		// Ends the program's output too, if our reader went away first.
		closesocket(conn);
	}

	WaitForSingleObject(child, INFINITE);
	return child_status;
}
