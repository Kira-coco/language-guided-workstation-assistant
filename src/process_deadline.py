"""Windows Job Object watchdog for one owned process tree."""
import ctypes as C
from ctypes import wintypes as W
import os
import subprocess
import sys
import time
import uuid

K = C.WinDLL('kernel32', use_last_error=True)
HANDLE = W.HANDLE
K.CreateJobObjectW.argtypes = [C.c_void_p, W.LPCWSTR]; K.CreateJobObjectW.restype = HANDLE
K.OpenJobObjectW.argtypes = [W.DWORD, W.BOOL, W.LPCWSTR]; K.OpenJobObjectW.restype = HANDLE
K.SetInformationJobObject.argtypes = [HANDLE, C.c_int, C.c_void_p, W.DWORD]; K.SetInformationJobObject.restype = W.BOOL
K.AssignProcessToJobObject.argtypes = [HANDLE, HANDLE]; K.AssignProcessToJobObject.restype = W.BOOL
K.IsProcessInJob.argtypes = [HANDLE, HANDLE, C.POINTER(W.BOOL)]; K.IsProcessInJob.restype = W.BOOL
K.TerminateJobObject.argtypes = [HANDLE, W.UINT]; K.TerminateJobObject.restype = W.BOOL
K.CloseHandle.argtypes = [HANDLE]; K.CloseHandle.restype = W.BOOL
K.GetCurrentProcess.restype = HANDLE
K.ResumeThread.argtypes = [HANDLE]; K.ResumeThread.restype = W.DWORD
K.TerminateProcess.argtypes = [HANDLE, W.UINT]; K.TerminateProcess.restype = W.BOOL
K.WaitForSingleObject.argtypes = [HANDLE, W.DWORD]; K.WaitForSingleObject.restype = W.DWORD
K.GetExitCodeProcess.argtypes = [HANDLE, C.POINTER(W.DWORD)]; K.GetExitCodeProcess.restype = W.BOOL
K.GetProcessTimes.argtypes = [HANDLE, C.POINTER(W.FILETIME), C.POINTER(W.FILETIME), C.POINTER(W.FILETIME), C.POINTER(W.FILETIME)]; K.GetProcessTimes.restype = W.BOOL
K.GetStdHandle.argtypes = [W.DWORD]; K.GetStdHandle.restype = HANDLE
K.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]; K.OpenProcess.restype = HANDLE

class IO_COUNTERS(C.Structure):
    _fields_ = [(n, C.c_ulonglong) for n in ('ReadOperationCount','WriteOperationCount','OtherOperationCount','ReadTransferCount','WriteTransferCount','OtherTransferCount')]
class BASIC_LIMIT(C.Structure):
    _fields_ = [('PerProcessUserTimeLimit', C.c_longlong), ('PerJobUserTimeLimit', C.c_longlong),
                ('LimitFlags', W.DWORD), ('MinimumWorkingSetSize', C.c_size_t), ('MaximumWorkingSetSize', C.c_size_t),
                ('ActiveProcessLimit', W.DWORD), ('Affinity', C.c_size_t), ('PriorityClass', W.DWORD), ('SchedulingClass', W.DWORD)]
class EXTENDED_LIMIT(C.Structure):
    _fields_ = [('BasicLimitInformation', BASIC_LIMIT), ('IoInfo', IO_COUNTERS),
                ('ProcessMemoryLimit', C.c_size_t), ('JobMemoryLimit', C.c_size_t),
                ('PeakProcessMemoryUsed', C.c_size_t), ('PeakJobMemoryUsed', C.c_size_t)]
class STARTUPINFO(C.Structure):
    _fields_ = [('cb',W.DWORD),('lpReserved',W.LPWSTR),('lpDesktop',W.LPWSTR),('lpTitle',W.LPWSTR),
                ('dwX',W.DWORD),('dwY',W.DWORD),('dwXSize',W.DWORD),('dwYSize',W.DWORD),
                ('dwXCountChars',W.DWORD),('dwYCountChars',W.DWORD),('dwFillAttribute',W.DWORD),
                ('dwFlags',W.DWORD),('wShowWindow',W.WORD),('cbReserved2',W.WORD),('lpReserved2',C.c_void_p),
                ('hStdInput',HANDLE),('hStdOutput',HANDLE),('hStdError',HANDLE)]
class PROCESS_INFORMATION(C.Structure):
    _fields_ = [('hProcess',HANDLE),('hThread',HANDLE),('dwProcessId',W.DWORD),('dwThreadId',W.DWORD)]
K.CreateProcessW.argtypes = [W.LPCWSTR,W.LPWSTR,C.c_void_p,C.c_void_p,W.BOOL,W.DWORD,C.c_void_p,W.LPCWSTR,C.POINTER(STARTUPINFO),C.POINTER(PROCESS_INFORMATION)]; K.CreateProcessW.restype = W.BOOL


def _check(ok, operation):
    if not ok:
        raise C.WinError(C.get_last_error(), operation)


def require_owned_job(*, allow_intermediate_parent=False, maximum_remaining_s=300):
    """Fail before Isaac initialization unless this process belongs to wrapper's job."""
    name = os.environ.get('C09_WATCHDOG_JOB_NAME','')
    parent = os.environ.get('C09_WATCHDOG_PARENT_PID','')
    value = os.environ.get('C09_WATCHDOG_DEADLINE_MONOTONIC','')
    try:
        deadline = float(value)
        i = sys.argv.index('--process-deadline')
        cli_deadline = float(sys.argv[i+1])
        if not name.startswith('Local\\C09Watchdog_') or (not allow_intermediate_parent and int(parent) != os.getppid()) or deadline != cli_deadline or not time.monotonic() < deadline <= time.monotonic()+maximum_remaining_s:
            raise ValueError('invalid watchdog identity or deadline')
    except (ValueError, IndexError):
        raise RuntimeError('Valid watchdog job, parent and matching deadline are required') from None
    job = K.OpenJobObjectW(0x0004, False, name)  # JOB_OBJECT_QUERY
    _check(job, 'OpenJobObjectW')
    intermediate=[]
    try:
        member = W.BOOL()
        _check(K.IsProcessInJob(K.GetCurrentProcess(), job, C.byref(member)), 'IsProcessInJob')
        if not member.value:
            raise RuntimeError('Current process is not in the watchdog job')
        if allow_intermediate_parent:
            import psutil
            ancestor=os.getppid();seen=set()
            for _ in range(16):
                if ancestor==int(parent):break
                if ancestor<=0 or ancestor in seen:raise RuntimeError('Watchdog parent chain is invalid')
                seen.add(ancestor)
                proc=psutil.Process(ancestor)
                if not proc.is_running():raise RuntimeError('Watchdog intermediate parent disappeared')
                handle=K.OpenProcess(0x1000,False,ancestor)
                _check(handle,'OpenProcess intermediate watchdog member')
                try:
                    inherited=W.BOOL()
                    _check(K.IsProcessInJob(handle,job,C.byref(inherited)),'IsProcessInJob intermediate parent')
                    if not inherited.value:raise RuntimeError('Intermediate parent is outside the watchdog job')
                finally:K.CloseHandle(handle)
                intermediate.append(ancestor);ancestor=proc.ppid()
            else:raise RuntimeError('Watchdog parent chain exceeds supported depth')
            if ancestor!=int(parent):raise RuntimeError('Watchdog owner was not found in the parent chain')
    finally:
        K.CloseHandle(job)
    return {'job_name':name,'parent_pid':int(parent),'deadline_monotonic':deadline,'verified_intermediate_parent_pids':intermediate}


def run_owned(command, deadline_monotonic, *, stdout=None, stderr=None, env=None):
    """Assign suspended process to a kill-on-close job, then run until exit/deadline."""
    import msvcrt
    start = time.monotonic()
    if deadline_monotonic <= start:
        raise ValueError('Deadline must be in the future')
    name = 'Local\\C09Watchdog_' + uuid.uuid4().hex
    job = K.CreateJobObjectW(None, name); _check(job, 'CreateJobObjectW')
    info = EXTENDED_LIMIT(); info.BasicLimitInformation.LimitFlags = 0x2000
    pi = PROCESS_INFORMATION(); duplicates = []
    try:
        _check(K.SetInformationJobObject(job, 9, C.byref(info), C.sizeof(info)), 'SetInformationJobObject')
        child_env = dict(os.environ if env is None else env)
        child_env.update(C09_WATCHDOG_JOB_NAME=name, C09_WATCHDOG_PARENT_PID=str(os.getpid()),
                         C09_WATCHDOG_DEADLINE_MONOTONIC=repr(deadline_monotonic))
        env_block = C.create_unicode_buffer('\0'.join(k+'='+v for k,v in sorted(child_env.items(), key=lambda kv:kv[0].upper()))+'\0\0')
        si = STARTUPINFO(); si.cb=C.sizeof(si)
        if stdout is not None or stderr is not None:
            si.dwFlags = 0x100
            devnull = open(os.devnull, 'r+b'); duplicates.append(devnull)
            def inheritable(file):
                fd=os.dup(file.fileno()); os.set_inheritable(fd, True)
                duplicates.append(fd); return msvcrt.get_osfhandle(fd)
            si.hStdInput = inheritable(devnull)
            si.hStdOutput = inheritable(stdout if stdout is not None else devnull)
            si.hStdError = inheritable(stderr if stderr is not None else devnull)
        cmdline = C.create_unicode_buffer(subprocess.list2cmdline([str(x) for x in command]))
        flags = 0x00000004 | 0x00000400  # CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT
        _check(K.CreateProcessW(str(command[0]),cmdline,None,None,bool(si.dwFlags),flags,env_block,None,C.byref(si),C.byref(pi)), 'CreateProcessW')
        try:
            _check(K.AssignProcessToJobObject(job, pi.hProcess), 'AssignProcessToJobObject')
            creation,exited,kernel,user = W.FILETIME(),W.FILETIME(),W.FILETIME(),W.FILETIME()
            _check(K.GetProcessTimes(pi.hProcess,C.byref(creation),C.byref(exited),C.byref(kernel),C.byref(user)), 'GetProcessTimes')
            created_ticks = (creation.dwHighDateTime << 32) | creation.dwLowDateTime
            expired_before_resume = time.monotonic() >= deadline_monotonic
            if not expired_before_resume and K.ResumeThread(pi.hThread) == 0xffffffff:
                raise C.WinError(C.get_last_error(), 'ResumeThread')
        except BaseException:
            K.TerminateProcess(pi.hProcess,1); K.WaitForSingleObject(pi.hProcess,5000)
            raise
        remaining = max(0, deadline_monotonic-time.monotonic())
        state = 0x102 if expired_before_resume else K.WaitForSingleObject(pi.hProcess, min(0xfffffffe, int(remaining*1000)))
        if state not in (0,0x102):
            raise C.WinError(C.get_last_error(), 'WaitForSingleObject')
        timed_out = state == 0x102
        termination_started = time.monotonic()
        # Root exit does not imply descendants exited. Reclaim the whole job.
        _check(K.TerminateJobObject(job, 124 if timed_out else 0), 'TerminateJobObject')
        K.WaitForSingleObject(pi.hProcess,5000)
        exit_code=W.DWORD(); _check(K.GetExitCodeProcess(pi.hProcess,C.byref(exit_code)), 'GetExitCodeProcess')
        return {'pid':int(pi.dwProcessId),'root_creation_filetime':created_ticks,'job_name':name,
                'start_monotonic':start,'deadline_monotonic':deadline_monotonic,
                'timed_out':timed_out,'expired_before_resume':expired_before_resume,'termination_started_monotonic':termination_started,
                'finished_monotonic':time.monotonic(),'returncode':int(exit_code.value),
                'cleanup':'TerminateJobObject on timeout or root exit; kill-on-job-close enabled'}
    finally:
        if pi.hThread: K.CloseHandle(pi.hThread)
        if pi.hProcess: K.CloseHandle(pi.hProcess)
        K.CloseHandle(job)
        for item in duplicates:
            if isinstance(item,int): os.close(item)
            else: item.close()
