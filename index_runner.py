"""One disposable Windows inference process per import, including its decoder children."""
import ctypes
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

GIB = 1024 ** 3


def pressure(folder):
    if shutil.disk_usage(folder).free < 2 * GIB:
        return '磁盘剩余不足 2 GB，等待释放空间'
    if sys.platform == 'win32':
        # MEMORYSTATUSEX starts with two DWORDs, followed by seven DWORDLONGs.
        data = (ctypes.c_uint64 * 8)()
        data[0] = ctypes.sizeof(data)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(data)):
            raise ctypes.WinError()
        if data[2] < max(3 * GIB, data[1] // 5) or data[4] < 4 * GIB:
            return '内存紧张，等待其他任务结束'
    return ''


def constrain():
    # This code runs in the child only. Keep the job handle alive until process exit.
    from ctypes import wintypes as w
    size = ctypes.c_size_t

    class Limits(ctypes.Structure):
        _fields_ = [('process_time', ctypes.c_int64), ('job_time', ctypes.c_int64),
                    ('flags', w.DWORD), ('min_ws', size), ('max_ws', size),
                    ('active', w.DWORD), ('affinity', size), ('priority', w.DWORD),
                    ('scheduling', w.DWORD), ('io', ctypes.c_uint64 * 6),
                    ('process_memory', size), ('job_memory', size),
                    ('peak_process', size), ('peak_job', size)]

    win = ctypes.WinDLL('kernel32', use_last_error=True)
    win.CreateJobObjectW.restype = w.HANDLE
    win.GetCurrentProcess.restype = w.HANDLE
    win.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    win.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    win.GetProcessAffinityMask.argtypes = [w.HANDLE, ctypes.POINTER(size), ctypes.POINTER(size)]
    proc = win.GetCurrentProcess()
    mask = size()
    if not win.GetProcessAffinityMask(proc, ctypes.byref(mask), ctypes.byref(size())):
        raise ctypes.WinError(ctypes.get_last_error())
    allowed = [1 << i for i in range(mask.value.bit_length()) if mask.value & (1 << i)]
    info = Limits()
    # JOB_OBJECT_LIMIT_AFFINITY, PRIORITY_CLASS, JOB_MEMORY and KILL_ON_JOB_CLOSE.
    info.flags = 0x10 | 0x20 | 0x200 | 0x2000
    count = max(1, min(4, len(allowed) // 4))
    info.affinity = sum(allowed[2:2 + count*2:2] if len(allowed) >= count*2 + 1 else allowed[:count])
    info.priority = 0x4000  # BELOW_NORMAL_PRIORITY_CLASS
    info.job_memory = 6 * GIB
    job = win.CreateJobObjectW(None, None)
    if not job or not win.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not win.AssignProcessToJobObject(job, proc):
        raise ctypes.WinError(ctypes.get_last_error())


def run(folder, stop):
    env = dict(os.environ, OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
    cmd = [sys.executable, '-I', '-B', '-X', 'utf8', str(Path(__file__).resolve()),
           str(folder.absolute())]
    with subprocess.Popen(cmd, env=env, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as child:
        deadline = time.monotonic() + 600
        while child.poll() is None:
            if stop.wait(.5):
                # All index writes are staged. Keep the incomplete marker for next launch.
                if child.poll() is None:
                    child.kill()
                return False
            if time.monotonic() > deadline:
                child.kill()
                raise subprocess.TimeoutExpired(cmd, 600)
        if child.returncode:
            raise subprocess.CalledProcessError(child.returncode, cmd)
    return True


def main(folder):
    if sys.platform == 'win32':
        constrain()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    if sys.stderr is None:
        sys.stderr = open(os.devnull, 'w', encoding='utf8')
    if sys.stdout is None:
        sys.stdout = sys.stderr
    import autoindex
    import library
    import material_match
    import engine
    engine.cv2.setNumThreads(1)
    library.BASE = folder.parent
    if library.directory(folder.name) != folder or folder.is_symlink() or folder.is_junction():
        raise ValueError('无效的索引目录')
    autoindex.build(folder)
    if (folder / autoindex.VERSION).exists():
        material_match.on_intake({'id': folder.name}, reuse=True)


if __name__ == '__main__':
    main(Path(sys.argv[1]))
