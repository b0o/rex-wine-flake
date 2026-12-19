// rex-bridge.exe: lets Rex for Windows, running under Wine, use the native
// Linux Rex server instead of its bundled Windows one.
//
// The app looks for its local server on the named pipe \\.\pipe\rex-<SID>.
// This serves that pipe and relays each connection to the Linux server's Unix
// socket, which Wine's AF_UNIX support reaches directly.
//
//   rex-bridge.exe --socket PATH [--ready PATH]
//
// --socket  the Linux server's socket, as Wine's connect() should see it
// --ready   a file (Windows path) to create once the pipe is served, so the
//           launcher can start the app only when it can connect
//
// Only one bridge runs per Wine prefix; later ones mark ready and exit.

#include <winsock2.h>
#include <windows.h>
#include <sddl.h>
#include <shellapi.h>
#include <stdio.h>

#define BUF_SIZE 65536

typedef struct {
	ADDRESS_FAMILY sun_family;
	char sun_path[108];
} sockaddr_unix;

static char sock_path[108];

static void die(const char *what)
{
	fprintf(stderr, "rex-bridge: %s failed (error %lu)\n", what, GetLastError());
	ExitProcess(1);
}

// The value after a command-line option, or NULL.
static const wchar_t *option(const wchar_t *name)
{
	int argc;
	LPWSTR *argv = CommandLineToArgvW(GetCommandLineW(), &argc);
	for (int i = 1; argv && i + 1 < argc; i++)
		if (wcscmp(argv[i], name) == 0) return argv[i + 1];
	return NULL;
}

static void mark_ready(void)
{
	const wchar_t *path = option(L"--ready");
	if (!path) return;
	HANDLE f = CreateFileW(path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, 0, NULL);
	if (f != INVALID_HANDLE_VALUE) CloseHandle(f);
}

// Blocking read or write on an overlapped pipe handle.
static BOOL pipe_io(HANDLE pipe, BOOL write, void *buf, DWORD len, DWORD *done)
{
	OVERLAPPED o = {0};
	o.hEvent = CreateEventW(NULL, TRUE, FALSE, NULL);
	if (!o.hEvent) return FALSE;
	BOOL ok = write ? WriteFile(pipe, buf, len, NULL, &o) : ReadFile(pipe, buf, len, NULL, &o);
	if (!ok && GetLastError() == ERROR_IO_PENDING) ok = TRUE;
	if (ok) ok = GetOverlappedResult(pipe, &o, done, TRUE);
	CloseHandle(o.hEvent);
	return ok;
}

typedef struct {
	HANDLE pipe;
	SOCKET sock;
	volatile LONG app_done; // the app side has finished
} conn;

// Server to app. When the server hangs up, cancel the pending pipe read until
// the other direction notices, so the app sees the connection drop.
static DWORD WINAPI server_to_app(LPVOID arg)
{
	conn *c = arg;
	char buf[BUF_SIZE];
	int n;
	DWORD w;
	while ((n = recv(c->sock, buf, sizeof buf, 0)) > 0) {
		for (char *p = buf; n > 0; p += w, n -= (int)w)
			if (!pipe_io(c->pipe, TRUE, p, (DWORD)n, &w) || w == 0) goto done;
	}
done:
	while (!c->app_done) {
		CancelIoEx(c->pipe, NULL);
		Sleep(20);
	}
	return 0;
}

static DWORD WINAPI serve(LPVOID arg)
{
	conn c = {arg, INVALID_SOCKET, 0};
	c.sock = socket(AF_UNIX, SOCK_STREAM, 0);
	sockaddr_unix addr = {AF_UNIX, {0}};
	memcpy(addr.sun_path, sock_path, sizeof addr.sun_path);
	if (c.sock == INVALID_SOCKET ||
		connect(c.sock, (struct sockaddr *)&addr, sizeof addr) != 0) {
		fprintf(stderr, "rex-bridge: cannot connect to %s (error %d)\n", sock_path,
			WSAGetLastError());
		if (c.sock != INVALID_SOCKET) closesocket(c.sock);
		DisconnectNamedPipe(c.pipe);
		CloseHandle(c.pipe);
		return 0;
	}
	HANDLE down = CreateThread(NULL, 0, server_to_app, &c, 0, NULL);
	if (down) {
		char buf[BUF_SIZE];
		DWORD n;
		while (pipe_io(c.pipe, FALSE, buf, sizeof buf, &n) && n > 0) {
			for (char *p = buf; n > 0;) {
				int w = send(c.sock, p, (int)n, 0);
				if (w <= 0) goto done;
				p += w;
				n -= (DWORD)w;
			}
		}
	done:
		InterlockedExchange(&c.app_done, 1);
		shutdown(c.sock, SD_BOTH);
		WaitForSingleObject(down, INFINITE);
		CloseHandle(down);
	}
	closesocket(c.sock);
	FlushFileBuffers(c.pipe);
	DisconnectNamedPipe(c.pipe);
	CloseHandle(c.pipe);
	return 0;
}

int main(void)
{
	CreateMutexW(NULL, FALSE, L"Local\\rex-bridge");
	if (GetLastError() == ERROR_ALREADY_EXISTS) {
		mark_ready();
		return 0;
	}

	const wchar_t *sock = option(L"--socket");
	if (!sock) {
		fprintf(stderr, "usage: rex-bridge.exe --socket PATH [--ready PATH]\n");
		return 2;
	}
	WideCharToMultiByte(CP_UTF8, 0, sock, -1, sock_path, sizeof sock_path - 1, NULL, NULL);
	WSADATA wsa;
	if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) die("WSAStartup");

	// The app names its pipe after the user's SID.
	HANDLE tok;
	BYTE info[256];
	DWORD len;
	LPWSTR sid;
	if (!OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &tok) ||
		!GetTokenInformation(tok, TokenUser, info, sizeof info, &len) ||
		!ConvertSidToStringSidW(((TOKEN_USER *)info)->User.Sid, &sid))
		die("reading the user SID");
	wchar_t name[256];
	_snwprintf(name, 256, L"\\\\.\\pipe\\rex-%ls", sid);

	// The app refuses a pipe that another account owns, and Wine makes new
	// objects owned by Administrators, so own it ourselves and admit only us.
	wchar_t sddl[400];
	_snwprintf(sddl, 400, L"O:%lsD:P(A;;GA;;;%ls)", sid, sid);
	SECURITY_ATTRIBUTES sa = {sizeof sa, NULL, FALSE};
	if (!ConvertStringSecurityDescriptorToSecurityDescriptorW(
		    sddl, SDDL_REVISION_1, &sa.lpSecurityDescriptor, NULL))
		die("building the pipe's security descriptor");

	BOOL first = TRUE;
	for (;;) {
		HANDLE pipe = CreateNamedPipeW(name,
			PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED |
				(first ? FILE_FLAG_FIRST_PIPE_INSTANCE : 0),
			PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT |
				PIPE_REJECT_REMOTE_CLIENTS,
			PIPE_UNLIMITED_INSTANCES, BUF_SIZE, BUF_SIZE, 0, &sa);
		if (pipe == INVALID_HANDLE_VALUE) {
			if (first) die("CreateNamedPipe");
			Sleep(100);
			continue;
		}
		if (first) {
			first = FALSE;
			fprintf(stderr, "rex-bridge: serving %ls for %s\n", name, sock_path);
			fflush(stderr);
			mark_ready();
		}
		OVERLAPPED o = {0};
		o.hEvent = CreateEventW(NULL, TRUE, FALSE, NULL);
		BOOL ok = ConnectNamedPipe(pipe, &o);
		DWORD err = GetLastError();
		DWORD n;
		if (!ok && err == ERROR_IO_PENDING) ok = GetOverlappedResult(pipe, &o, &n, TRUE);
		else if (!ok && err == ERROR_PIPE_CONNECTED) ok = TRUE;
		CloseHandle(o.hEvent);
		HANDLE t = ok ? CreateThread(NULL, 0, serve, pipe, 0, NULL) : NULL;
		if (t) CloseHandle(t);
		else CloseHandle(pipe);
	}
}
