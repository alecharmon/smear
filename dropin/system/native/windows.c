// What `dropin/system` needs from Windows. Windows has no fork and no exec, so a part of the job is a second process of the
// same program, and the program that comes next is a child whose status this process passes on.
//
// Every process that is started gets exactly the handles it needs. Names come in as UTF-8 and are turned into UTF-16 here.
#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#endif
#include <windows.h>
#include <aclapi.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

// The numbers that the rest of the program knows for these errors.
enum { NO_ENTRY = 2, IO = 5, NO_MEMORY = 12, DENIED = 13, NO_SPACE = 28, BROKEN_PIPE = 32 };

static int32_t number_of(DWORD e) {
    switch (e) {
        case ERROR_SUCCESS: return 0;
        case ERROR_FILE_NOT_FOUND: case ERROR_PATH_NOT_FOUND: return NO_ENTRY;
        case ERROR_ACCESS_DENIED: case ERROR_BAD_EXE_FORMAT: case ERROR_SHARING_VIOLATION: return DENIED;
        case ERROR_BROKEN_PIPE: case ERROR_NO_DATA: case ERROR_PIPE_NOT_CONNECTED: return BROKEN_PIPE;
        case ERROR_DISK_FULL: case ERROR_HANDLE_DISK_FULL: return NO_SPACE;
        case ERROR_NOT_ENOUGH_MEMORY: case ERROR_OUTOFMEMORY: return NO_MEMORY;
        default: return IO;
    }
}

static HANDLE handle_of(int32_t n) { return (HANDLE)(intptr_t)n; }
static BOOL is_open(HANDLE h) { return h != NULL && h != INVALID_HANDLE_VALUE; }

static wchar_t *wide(const char *s) {
    int n = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, s, -1, NULL, 0);
    if (n <= 0) return NULL;
    wchar_t *w = malloc((size_t)n * sizeof *w);
    if (w) MultiByteToWideChar(CP_UTF8, 0, s, -1, w, n);
    return w;
}

static wchar_t *own_path(void) {
    for (DWORD room = 512; room <= 32768; room *= 2) {
        wchar_t *w = malloc(room * sizeof *w);
        if (!w) return NULL;
        DWORD n = GetModuleFileNameW(NULL, w, room);
        if (n > 0 && n < room) return w;
        free(w);
        if (n == 0) return NULL;
    }
    return NULL;
}

// One command line from words, by the rules of CommandLineToArgvW.
static wchar_t *command_line(const uint64_t *args) {
    size_t room = 1;
    for (const uint64_t *a = args; *a; a++) room += 2 * strlen((const char *)(uintptr_t)*a) + 3;
    wchar_t *out = malloc(room * sizeof *out), *to = out;
    if (!out) return NULL;
    for (const uint64_t *a = args; *a; a++) {
        wchar_t *word = wide((const char *)(uintptr_t)*a);
        if (!word) { free(out); return NULL; }
        if (a != args) *to++ = L' ';
        BOOL quoted = !*word || wcspbrk(word, L" \t\n\v\"") != NULL;
        if (quoted) *to++ = L'"';
        size_t slashes = 0;
        for (const wchar_t *c = word; *c; c++) {
            if (*c == L'\\') { slashes++; continue; }
            // Backslashes count twice only in front of a quote.
            for (size_t i = 0; i < (*c == L'"' ? 2 * slashes + 1 : slashes); i++) *to++ = L'\\';
            slashes = 0;
            *to++ = *c;
        }
        for (size_t i = 0; i < (quoted ? 2 * slashes : slashes); i++) *to++ = L'\\';
        if (quoted) *to++ = L'"';
        free(word);
    }
    *to = 0;
    return out;
}

// The signal that asked this process to stop, or 0.
static volatile LONG asked;

static BOOL WINAPI on_event(DWORD what) {
    BOOL key = what == CTRL_C_EVENT || what == CTRL_BREAK_EVENT;
    InterlockedCompareExchange(&asked, key ? 2 : 15, 0);
    // Windows ends the process when this returns for the others. The main thread cleans up and ends it itself.
    if (!key) Sleep(INFINITE);
    return TRUE;
}

// The child gets every key that this process gets. Here they only must not end it before the child has ended.
static void outlive_child(void) {
    static BOOL set;
    if (!set) set = SetConsoleCtrlHandler(on_event, TRUE);
}

// A job that ends its processes when this process ends, however that happens.
static HANDLE leash(void) {
    HANDLE job = CreateJobObjectW(NULL, NULL);
    if (!job) return NULL;
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION x = {0};
    x.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if (!SetInformationJobObject(job, JobObjectExtendedLimitInformation, &x, sizeof x)) { CloseHandle(job); return NULL; }
    return job;
}

static HANDLE inheritable(HANDLE h) {
    HANDLE copy = NULL;
    if (!is_open(h) || !DuplicateHandle(GetCurrentProcess(), h, GetCurrentProcess(), &copy, 0, TRUE, DUPLICATE_SAME_ACCESS)) return NULL;
    return copy;
}

// Starts a program with these three standard handles and at most one more. Gives the process, or NULL with GetLastError.
static HANDLE start(const wchar_t *path, wchar_t *line, HANDLE in, HANDLE out, HANDLE err, HANDLE more, HANDLE job, DWORD flags) {
    HANDLE pass[4];
    DWORD count = 0;
    STARTUPINFOEXW s = {0};
    s.StartupInfo.cb = sizeof s;
    s.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
    if ((s.StartupInfo.hStdInput = inheritable(in))) pass[count++] = s.StartupInfo.hStdInput;
    if ((s.StartupInfo.hStdOutput = inheritable(out))) pass[count++] = s.StartupInfo.hStdOutput;
    if ((s.StartupInfo.hStdError = inheritable(err))) pass[count++] = s.StartupInfo.hStdError;
    DWORD copies = count;
    if (is_open(more)) pass[count++] = more;
    PROCESS_INFORMATION p = {0};
    DWORD e = ERROR_SUCCESS;
    SIZE_T size = 0;
    InitializeProcThreadAttributeList(NULL, 2, 0, &size);
    s.lpAttributeList = malloc(size);
    if (!s.lpAttributeList) {
        e = ERROR_OUTOFMEMORY;
    } else if (!InitializeProcThreadAttributeList(s.lpAttributeList, 2, 0, &size)) {
        e = GetLastError();
    } else {
        if ((count && !UpdateProcThreadAttribute(s.lpAttributeList, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST, pass, count * sizeof *pass, NULL, NULL)) ||
            (job && !UpdateProcThreadAttribute(s.lpAttributeList, 0, PROC_THREAD_ATTRIBUTE_JOB_LIST, &job, sizeof job, NULL, NULL)) ||
            !CreateProcessW(path, line, NULL, NULL, count > 0, flags | EXTENDED_STARTUPINFO_PRESENT, NULL, NULL, &s.StartupInfo, &p)) e = GetLastError();
        DeleteProcThreadAttributeList(s.lpAttributeList);
    }
    free(s.lpAttributeList);
    for (DWORD i = 0; i < copies; i++) CloseHandle(pass[i]);
    if (p.hThread) CloseHandle(p.hThread);
    SetLastError(e);
    return p.hProcess;
}

static DWORD status_of(HANDLE process) {
    DWORD code = 1;
    WaitForSingleObject(process, INFINITE);
    GetExitCodeProcess(process, &code);
    CloseHandle(process);
    return code;
}

// Blood before 0.0.26 can leave a call of this function in a program for Windows, where no library has it (anomalyco/blood issue 9582). A strong one from the compiler goes first.
__attribute__((weak)) unsigned __int128 __udivti3(unsigned __int128 a, unsigned __int128 b) {
    unsigned __int128 q = 0, r = 0;
    if (!(a >> 64) && !(b >> 64)) return (uint64_t)a / (uint64_t)b;
    for (int i = 127; i >= 0; i--) {
        BOOL over = (BOOL)(r >> 127);
        r = r << 1 | (a >> i & 1);
        if (over || r >= b) { r -= b; q |= (unsigned __int128)1 << i; }
    }
    return q;
}

// ---- Handles as numbers. Those of Windows fit in 32 bits, also in a 64-bit process.

int32_t smear_win_pipe(int32_t ends[2]) {
    HANDLE from, to;
    if (!CreatePipe(&from, &to, NULL, 65536)) return -1;
    ends[0] = (int32_t)(intptr_t)from;
    ends[1] = (int32_t)(intptr_t)to;
    return 0;
}

void smear_win_close(int32_t h) { if (is_open(handle_of(h))) CloseHandle(handle_of(h)); }

static int32_t write_whole(HANDLE h, const uint8_t *d, uint64_t n) {
    while (n) {
        DWORD done = 0;
        if (!WriteFile(h, d, n > 1u << 26 ? 1u << 26 : (DWORD)n, &done, NULL)) return number_of(GetLastError());
        if (!done) return IO;
        d += done;
        n -= done;
    }
    return 0;
}

int32_t smear_win_write(int32_t h, const uint8_t *d, uint64_t n) { return write_whole(handle_of(h), d, n); }
int32_t smear_win_write_out(const uint8_t *d, uint64_t n) { return write_whole(GetStdHandle(STD_OUTPUT_HANDLE), d, n); }

// Gives how many bytes came; 0 at the end or after an error.
int64_t smear_win_read(int32_t h, uint8_t *d, uint64_t n) {
    DWORD got = 0;
    return ReadFile(handle_of(h), d, n > 1u << 26 ? 1u << 26 : (DWORD)n, &got, NULL) ? got : 0;
}

// The file may have been opened for overlapped work, so the place goes along and the end is waited for.
static BOOL at_place(HANDLE h, uint64_t at, uint8_t d[8], BOOL writes) {
    OVERLAPPED o = {0};
    o.Offset = (DWORD)at;
    o.OffsetHigh = (DWORD)(at >> 32);
    o.hEvent = CreateEventW(NULL, TRUE, FALSE, NULL);
    if (!o.hEvent) return FALSE;
    DWORD n = 0;
    BOOL ok = writes ? WriteFile(h, d, 8, NULL, &o) : ReadFile(h, d, 8, NULL, &o);
    if (ok || GetLastError() == ERROR_IO_PENDING) ok = GetOverlappedResult(h, &o, &n, TRUE);
    CloseHandle(o.hEvent);
    return ok && n == 8;
}

void smear_win_count_up(int32_t h, uint64_t at, uint64_t by) {
    uint8_t d[8] = {0};
    uint64_t n = 0;
    if (at_place(handle_of(h), at, d, FALSE)) memcpy(&n, d, 8);
    n += by;
    memcpy(d, &n, 8);
    at_place(handle_of(h), at, d, TRUE);
}

int32_t smear_win_is_terminal(int32_t fd) {
    DWORD mode;
    return GetConsoleMode(GetStdHandle(fd == 0 ? STD_INPUT_HANDLE : fd == 1 ? STD_OUTPUT_HANDLE : STD_ERROR_HANDLE), &mode);
}

// The place of standard input in its file, or -1 when it is no file.
int64_t smear_win_stdin_place(void) {
    HANDLE h = GetStdHandle(STD_INPUT_HANDLE);
    LARGE_INTEGER none = {0}, at;
    return is_open(h) && GetFileType(h) == FILE_TYPE_DISK && SetFilePointerEx(h, none, &at, FILE_CURRENT) ? at.QuadPart : -1;
}

void smear_win_stdin_rewind(int64_t at) {
    LARGE_INTEGER to;
    to.QuadPart = at;
    SetFilePointerEx(GetStdHandle(STD_INPUT_HANDLE), to, NULL, FILE_BEGIN);
}

// ---- Parts of this program in processes of their own.

static const wchar_t PART[] = L"SMEAR_PART";

// Starts this program again. What the new process is to do stands in the environment, where only it finds the text.
static HANDLE start_part(const char *text, wchar_t *line, BOOL quiet, int32_t more, HANDLE job, DWORD flags) {
    HANDLE process = NULL;
    DWORD e = ERROR_OUTOFMEMORY;
    wchar_t *path = own_path(), *part = wide(text);
    if (path && part && line) {
        SetHandleInformation(handle_of(more), HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT);
        SetEnvironmentVariableW(PART, part);
        process = start(path, line, quiet ? NULL : GetStdHandle(STD_INPUT_HANDLE), quiet ? NULL : GetStdHandle(STD_OUTPUT_HANDLE),
                        quiet ? NULL : GetStdHandle(STD_ERROR_HANDLE), handle_of(more), job, flags);
        e = GetLastError();
        SetEnvironmentVariableW(PART, NULL);
        SetHandleInformation(handle_of(more), HANDLE_FLAG_INHERIT, 0);
    }
    free(path);
    free(part);
    SetLastError(e);
    return process;
}

// The text for this process, taken out of the environment so that no other program gets it. Gives its length, or -1.
int64_t smear_win_part(uint8_t *to, uint64_t room) {
    DWORD n = GetEnvironmentVariableW(PART, NULL, 0);
    if (!n) return -1;
    wchar_t *w = malloc(n * sizeof *w);
    if (!w) return -1;
    int got = 0;
    if (GetEnvironmentVariableW(PART, w, n) == n - 1) got = WideCharToMultiByte(CP_UTF8, 0, w, -1, (char *)to, room > INT32_MAX ? INT32_MAX : (int)room, NULL, NULL);
    free(w);
    SetEnvironmentVariableW(PART, NULL);
    return (int64_t)got - 1;
}

// Does the job in a second process with the same command line and waits for it. `how[0]` tells how it ended:
// 0 with the status how[1], 1 by a fault, 2 by the signal how[1].
void smear_win_split(const char *text, int32_t note, int32_t how[2]) {
    how[0] = 1;
    how[1] = 0;
    HANDLE job = leash();
    wchar_t *line = _wcsdup(GetCommandLineW());
    outlive_child();
    HANDLE process = job ? start_part(text, line, FALSE, note, job, 0) : NULL;
    free(line);
    if (process) {
        DWORD code = status_of(process);
        LONG number = asked;
        if (!number && code == (DWORD)STATUS_CONTROL_C_EXIT) number = 2;
        if (number) { how[0] = 2; how[1] = number; }
        else if (code < 256) { how[0] = 0; how[1] = (int32_t)code; }
    }
    if (job) CloseHandle(job);
}

// Starts the process that cleans up when this one is killed. It holds none of the open files but its end of the pipe.
int32_t smear_win_broom(const char *text, int32_t from) {
    wchar_t line[] = L"smear";
    HANDLE process = start_part(text, line, TRUE, from, NULL, CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP);
    if (!process) return -1;
    CloseHandle(process);
    return 0;
}

// ---- Other programs.

static struct { HANDLE in, file, to; wchar_t *path, *folder; } feed;

static DWORD WINAPI feeder(void *none) {
    (void)none;
    static uint8_t d[65536];
    HANDLE from[2] = { feed.file, feed.in };
    for (int i = 0; i < 2; i++) {
        DWORD n;
        while (ReadFile(from[i], d, sizeof d, &n, NULL) && n) if (write_whole(feed.to, d, n)) goto end;
        if (!i) CloseHandle(feed.file);
    }
end:
    CloseHandle(feed.to);
    return 0;
}

// Makes the kept file, and behind it what is still to come through standard input, the standard input of the next program.
void smear_win_feed(const char *file, const char *folder) {
    HANDLE from;
    feed.path = wide(file);
    feed.folder = wide(folder);
    if (!feed.path || !feed.folder) return;
    feed.in = GetStdHandle(STD_INPUT_HANDLE);
    feed.file = CreateFileW(feed.path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, NULL);
    if (!is_open(feed.file) || !CreatePipe(&from, &feed.to, NULL, 65536)) return;
    SetStdHandle(STD_INPUT_HANDLE, from);
    HANDLE thread = CreateThread(NULL, 0, feeder, NULL, 0, NULL);
    if (thread) CloseHandle(thread); else CloseHandle(feed.to);
}

static void end_feed(void) {
    if (!feed.path || !feed.folder) return;
    // The thread may still have the file open for a moment, when the program did not read all of it.
    for (int i = 0; i < 100; i++) {
        DeleteFileW(feed.path);
        if (RemoveDirectoryW(feed.folder) || GetLastError() == ERROR_FILE_NOT_FOUND) return;
        Sleep(10);
    }
}

static HANDLE start_other(const char *path, const uint64_t *args, HANDLE in, HANDLE out, HANDLE err, HANDLE job, DWORD flags) {
    wchar_t *name = wide(path), *line = command_line(args);
    HANDLE process = NULL;
    DWORD e = ERROR_INVALID_NAME;
    if (name && line) {
        process = start(name, line, in, out, err, NULL, job, flags);
        e = GetLastError();
    }
    free(name);
    free(line);
    SetLastError(e);
    return process;
}

// Lets another program do everything that is left and ends with its status, all 32 bits of it. Only a failure to start comes back.
int32_t smear_win_become(const char *path, const uint64_t *args) {
    HANDLE in = GetStdHandle(STD_INPUT_HANDLE), job = leash();
    outlive_child();
    HANDLE process = start_other(path, args, in, GetStdHandle(STD_OUTPUT_HANDLE), GetStdHandle(STD_ERROR_HANDLE), job, 0);
    if (!process) {
        DWORD e = GetLastError();
        if (job) CloseHandle(job);
        end_feed();
        return number_of(e);
    }
    // With this end closed the feeding thread sees when nobody reads any more.
    if (feed.path) CloseHandle(in);
    DWORD code = status_of(process);
    end_feed();
    ExitProcess(code);
}

int32_t smear_win_run_quietly(const char *path, const uint64_t *args) {
    HANDLE process = start_other(path, args, NULL, NULL, NULL, NULL, CREATE_NO_WINDOW);
    if (!process) return 127;
    DWORD code = status_of(process);
    return code < 256 ? (int32_t)code : 127;
}

// Passes on what a program writes, without the first `skip` bytes. `left` tells how many of those did not come.
int32_t smear_win_run_past(const char *path, const uint64_t *args, uint64_t skip, uint64_t *left) {
    static uint8_t d[1 << 20];
    HANDLE from, to, job = leash();
    *left = skip;
    if (!CreatePipe(&from, &to, NULL, sizeof d)) return 126;
    outlive_child();
    HANDLE process = start_other(path, args, GetStdHandle(STD_INPUT_HANDLE), to, GetStdHandle(STD_ERROR_HANDLE), job, 0);
    CloseHandle(to);
    if (!process) { CloseHandle(from); return 126; }
    DWORD n;
    while (ReadFile(from, d, sizeof d, &n, NULL) && n) {
        DWORD off = *left < n ? (DWORD)*left : n;
        *left -= off;
        if (off < n && write_whole(GetStdHandle(STD_OUTPUT_HANDLE), d + off, n - off)) break;
    }
    // Closed before the end, this end lets the other program see that nobody reads.
    CloseHandle(from);
    DWORD code = status_of(process);
    return code < 256 ? (int32_t)code : 1;
}

// ---- Files.

// Whether a new file can take the place of this one without a loss: no attributes that somebody set
// and no rights of its own. Further streams, such as the mark of a download, are lost with ffmpeg too.
int32_t smear_win_is_ordinary(const char *path) {
    int32_t yes = 0;
    wchar_t *w = wide(path);
    if (!w) return 0;
    DWORD odd = FILE_ATTRIBUTE_READONLY | FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM | FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_DEVICE |
                FILE_ATTRIBUTE_SPARSE_FILE | FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_COMPRESSED | FILE_ATTRIBUTE_OFFLINE | FILE_ATTRIBUTE_ENCRYPTED;
    DWORD a = GetFileAttributesW(w);
    if (a == INVALID_FILE_ATTRIBUTES || a & odd) goto end;
    PSECURITY_DESCRIPTOR d = NULL;
    PACL list = NULL;
    if (GetNamedSecurityInfoW(w, SE_FILE_OBJECT, DACL_SECURITY_INFORMATION, NULL, NULL, &list, NULL, &d) != ERROR_SUCCESS) goto end;
    SECURITY_DESCRIPTOR_CONTROL control = 0;
    DWORD version;
    yes = GetSecurityDescriptorControl(d, &control, &version) && !(control & SE_DACL_PROTECTED);
    for (DWORD i = 0; yes && list && i < list->AceCount; i++) {
        ACE_HEADER *x;
        if (!GetAce(list, i, (void **)&x) || !(x->AceFlags & INHERITED_ACE)) yes = 0;
    }
    LocalFree(d);
end:
    free(w);
    return yes;
}

void smear_win_exit(int32_t status) { ExitProcess((UINT)status); }

// The processor that this program was built for, as the header of its own file tells it (PE Format, "Machine Types"), or 0.
int32_t smear_win_machine(void) {
    const BYTE *own = (const BYTE *)GetModuleHandleW(NULL);
    if (!own) return 0;
    const IMAGE_DOS_HEADER *front = (const IMAGE_DOS_HEADER *)own;
    if (front->e_magic != IMAGE_DOS_SIGNATURE) return 0;
    const IMAGE_NT_HEADERS *head = (const IMAGE_NT_HEADERS *)(own + front->e_lfanew);
    return head->Signature == IMAGE_NT_SIGNATURE ? (int32_t)head->FileHeader.Machine : 0;
}
#else
// Nothing of this is needed elsewhere.
typedef int smear_win_nothing;
#endif
