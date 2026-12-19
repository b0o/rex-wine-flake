// normaliz.dll: keeps Rex for Windows from knowing its window is maximized.
//
// A Wayland compositor's maximize (such as niri's maximize-to-edges) fills
// the output around its bars. Wine passes that on as a Win32 maximized
// window, and Rex, like other Windows apps that draw their own frame, then
// lays itself out in the monitor's work area instead of its window. Wayland
// has no work area, so Wine reports the whole monitor and the bottom of Rex
// lands under the bar. A window that doesn't know it's maximized just fills
// itself, as Rex does when tiled.
//
// Rex imports Normaliz.dll for two functions, so this stands in for it (the
// launcher puts it in system32 in place of Wine's placeholder, with
// WINEDLLOVERRIDES=normaliz=n), passes those two through to Wine's, and on
// load points Rex's imports of the user32 functions that report the
// maximized state at versions that leave it out.

#include <windows.h>

static BOOL(WINAPI *real_GetWindowPlacement)(HWND, WINDOWPLACEMENT *);
static LONG(WINAPI *real_GetWindowLongW)(HWND, int);
static LONG_PTR(WINAPI *real_GetWindowLongPtrW)(HWND, int);
static ATOM(WINAPI *real_RegisterClassExW)(const WNDCLASSEXW *);

static BOOL WINAPI hook_IsZoomed(HWND hwnd)
{
	(void)hwnd;
	return FALSE;
}

static BOOL WINAPI hook_GetWindowPlacement(HWND hwnd, WINDOWPLACEMENT *wp)
{
	BOOL ret = real_GetWindowPlacement(hwnd, wp);
	if (ret && wp->showCmd == SW_SHOWMAXIMIZED) {
		wp->showCmd = SW_SHOWNORMAL;
		wp->flags &= ~WPF_RESTORETOMAXIMIZED;
	}
	return ret;
}

static LONG WINAPI hook_GetWindowLongW(HWND hwnd, int index)
{
	LONG ret = real_GetWindowLongW(hwnd, index);
	return index == GWL_STYLE ? (ret & ~WS_MAXIMIZE) : ret;
}

static LONG_PTR WINAPI hook_GetWindowLongPtrW(HWND hwnd, int index)
{
	LONG_PTR ret = real_GetWindowLongPtrW(hwnd, index);
	return index == GWL_STYLE ? (ret & ~(LONG_PTR)WS_MAXIMIZE) : ret;
}

// Window procedures of the classes Rex registers, by class atom, so WM_SIZE
// can report a maximized window as restored.
static struct {
	ATOM atom;
	WNDPROC proc;
} classes[32];
static int classes_count;

static LRESULT CALLBACK wrap_wndproc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
	ATOM atom = (ATOM)GetClassLongPtrW(hwnd, GCW_ATOM);
	WNDPROC proc = DefWindowProcW;

	for (int i = 0; i < classes_count; i++) {
		if (classes[i].atom == atom) {
			proc = classes[i].proc;
			break;
		}
	}
	if (msg == WM_SIZE && wp == SIZE_MAXIMIZED) wp = SIZE_RESTORED;
	return CallWindowProcW(proc, hwnd, msg, wp, lp);
}

static ATOM WINAPI hook_RegisterClassExW(const WNDCLASSEXW *wc)
{
	WNDCLASSEXW copy;
	ATOM atom;

	if (!wc || classes_count == ARRAYSIZE(classes)) return real_RegisterClassExW(wc);
	copy = *wc;
	copy.lpfnWndProc = wrap_wndproc;
	if ((atom = real_RegisterClassExW(&copy))) {
		classes[classes_count].atom = atom;
		classes[classes_count].proc = wc->lpfnWndProc;
		classes_count++;
	}
	return atom;
}

// Point an import of the main executable at a replacement, returning the
// original.
static void *hook_import(HMODULE module, const char *dll, const char *name, void *hook)
{
	BYTE *base = (BYTE *)module;
	IMAGE_NT_HEADERS *nt = (IMAGE_NT_HEADERS *)(base + ((IMAGE_DOS_HEADER *)base)->e_lfanew);
	IMAGE_DATA_DIRECTORY *dir = &nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
	IMAGE_IMPORT_DESCRIPTOR *imp;

	if (!dir->VirtualAddress) return NULL;
	for (imp = (IMAGE_IMPORT_DESCRIPTOR *)(base + dir->VirtualAddress); imp->Name; imp++) {
		if (lstrcmpiA((const char *)(base + imp->Name), dll)) continue;
		IMAGE_THUNK_DATA *names = (IMAGE_THUNK_DATA *)(base +
			(imp->OriginalFirstThunk ? imp->OriginalFirstThunk : imp->FirstThunk));
		IMAGE_THUNK_DATA *addrs = (IMAGE_THUNK_DATA *)(base + imp->FirstThunk);
		for (; names->u1.AddressOfData; names++, addrs++) {
			if (IMAGE_SNAP_BY_ORDINAL(names->u1.Ordinal)) continue;
			IMAGE_IMPORT_BY_NAME *by_name =
				(IMAGE_IMPORT_BY_NAME *)(base + names->u1.AddressOfData);
			if (lstrcmpA((const char *)by_name->Name, name)) continue;
			void *orig = (void *)addrs->u1.Function;
			DWORD old;
			VirtualProtect(&addrs->u1.Function, sizeof(void *), PAGE_READWRITE, &old);
			addrs->u1.Function = (ULONG_PTR)hook;
			VirtualProtect(&addrs->u1.Function, sizeof(void *), old, &old);
			return orig;
		}
	}
	return NULL;
}

BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, void *reserved)
{
	(void)reserved;
	if (reason != DLL_PROCESS_ATTACH) return TRUE;
	DisableThreadLibraryCalls(instance);

	HMODULE exe = GetModuleHandleW(NULL);
	HMODULE user32 = GetModuleHandleW(L"user32.dll");
	real_GetWindowPlacement = (void *)GetProcAddress(user32, "GetWindowPlacement");
	real_GetWindowLongW = (void *)GetProcAddress(user32, "GetWindowLongW");
	real_GetWindowLongPtrW = (void *)GetProcAddress(user32, "GetWindowLongPtrW");
	real_RegisterClassExW = (void *)GetProcAddress(user32, "RegisterClassExW");

	hook_import(exe, "user32.dll", "IsZoomed", hook_IsZoomed);
	hook_import(exe, "user32.dll", "GetWindowPlacement", hook_GetWindowPlacement);
	hook_import(exe, "user32.dll", "GetWindowLongW", hook_GetWindowLongW);
	hook_import(exe, "user32.dll", "GetWindowLongPtrW", hook_GetWindowLongPtrW);
	hook_import(exe, "user32.dll", "RegisterClassExW", hook_RegisterClassExW);
	return TRUE;
}

// The two functions Rex imports from Normaliz.dll, from Wine's kernelbase,
// exported under their own names by the build (see default.nix).
static FARPROC kernelbase(const char *name)
{
	HMODULE module = GetModuleHandleW(L"kernelbase.dll");
	if (!module) module = LoadLibraryW(L"kernelbase.dll");
	return module ? GetProcAddress(module, name) : NULL;
}

int WINAPI shim_IdnToAscii(DWORD flags, const WCHAR *src, int srclen, WCHAR *dst, int dstlen)
{
	static int(WINAPI * real)(DWORD, const WCHAR *, int, WCHAR *, int);
	if (!real) real = (void *)kernelbase("IdnToAscii");
	if (!real) {
		SetLastError(ERROR_PROC_NOT_FOUND);
		return 0;
	}
	return real(flags, src, srclen, dst, dstlen);
}

int WINAPI shim_IdnToUnicode(DWORD flags, const WCHAR *src, int srclen, WCHAR *dst, int dstlen)
{
	static int(WINAPI * real)(DWORD, const WCHAR *, int, WCHAR *, int);
	if (!real) real = (void *)kernelbase("IdnToUnicode");
	if (!real) {
		SetLastError(ERROR_PROC_NOT_FOUND);
		return 0;
	}
	return real(flags, src, srclen, dst, dstlen);
}
