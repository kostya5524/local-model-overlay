"""Read foreground window geometry without reading titles or application content."""
import ctypes
import os
import sys
from ctypes import wintypes

SHELL_CLASSES = {'Progman','WorkerW','Shell_TrayWnd','Shell_SecondaryTrayWnd'}


def restore_above_taskbar(overlay_handle):
    """Repair Explorer covering the strip, without jumping over other overlays."""
    if sys.platform != 'win32':
        return False
    user = ctypes.windll.user32
    user.GetWindow.argtypes = [wintypes.HWND,wintypes.UINT]
    user.GetWindow.restype = wintypes.HWND
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.GetClassNameW.argtypes = [wintypes.HWND,wintypes.LPWSTR,ctypes.c_int]
    hwnd = user.GetWindow(overlay_handle,3)  # GW_HWNDPREV: immediately above.
    while hwnd and not user.IsWindowVisible(hwnd):
        hwnd = user.GetWindow(hwnd,3)
    if not hwnd:
        return False
    name = ctypes.create_unicode_buffer(256)
    user.GetClassNameW(hwnd,name,256)
    if name.value not in {'Shell_TrayWnd','Shell_SecondaryTrayWnd'}:
        return False
    position = user.SetWindowPos
    position.argtypes = [wintypes.HWND,wintypes.HWND,ctypes.c_int,ctypes.c_int,
                         ctypes.c_int,ctypes.c_int,wintypes.UINT]
    position.restype = wintypes.BOOL
    return bool(position(overlay_handle,wintypes.HWND(-1),0,0,0,0,0x0013))


def covers_monitor(rect, monitor, tolerance=3):
    return (abs(rect.left-monitor.left) <= tolerance
            and abs(rect.top-monitor.top) <= tolerance
            and abs(rect.right-monitor.right) <= tolerance
            and abs(rect.bottom-monitor.bottom) <= tolerance)


def foreground_is_fullscreen(overlay_handle):
    if sys.platform != 'win32':
        return False
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = wintypes.HWND
    user.MonitorFromWindow.argtypes = [wintypes.HWND,wintypes.DWORD]
    user.MonitorFromWindow.restype = wintypes.HANDLE
    user.GetWindowRect.argtypes = [wintypes.HWND,ctypes.POINTER(wintypes.RECT)]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
    user.GetClassNameW.argtypes = [wintypes.HWND,wintypes.LPWSTR,ctypes.c_int]
    user.IsIconic.argtypes = [wintypes.HWND]
    class MonitorInfo(ctypes.Structure):
        _fields_ = [('cbSize',wintypes.DWORD),('rcMonitor',wintypes.RECT),
                    ('rcWork',wintypes.RECT),('dwFlags',wintypes.DWORD)]
    user.GetMonitorInfoW.argtypes = [wintypes.HANDLE,ctypes.POINTER(MonitorInfo)]
    hwnd = user.GetForegroundWindow()
    if not hwnd or hwnd == overlay_handle or user.IsIconic(hwnd):
        return False
    pid = wintypes.DWORD()
    user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
    if pid.value == os.getpid():
        return False
    name = ctypes.create_unicode_buffer(256)
    user.GetClassNameW(hwnd,name,256)
    if name.value in SHELL_CLASSES:
        return False
    monitor = user.MonitorFromWindow(hwnd,2)
    if not monitor or monitor != user.MonitorFromWindow(overlay_handle,2):
        return False
    info = MonitorInfo()
    info.cbSize = ctypes.sizeof(info)
    if not user.GetMonitorInfoW(monitor,ctypes.byref(info)):
        return False
    rect = wintypes.RECT()
    try:
        dwm = ctypes.windll.dwmapi.DwmGetWindowAttribute
        dwm.argtypes = [wintypes.HWND,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD]
        success = dwm(hwnd,9,ctypes.byref(rect),ctypes.sizeof(rect)) == 0
    except (AttributeError,OSError):
        success = False
    if not success and not user.GetWindowRect(hwnd,ctypes.byref(rect)):
        return False
    return covers_monitor(rect,info.rcMonitor)
