"""Receive Explorer file drops on an existing Tk window."""
import ctypes as ct
from ctypes import wintypes as wt


def register(root, on_drop):
    shell = ct.WinDLL("shell32")
    controls = ct.WinDLL("comctl32")
    word = ct.c_size_t
    signed_word = ct.c_ssize_t
    callback_type = ct.WINFUNCTYPE(signed_word, wt.HWND, wt.UINT, word, signed_word, word, word)

    shell.DragAcceptFiles.argtypes = (wt.HWND, wt.BOOL)
    shell.DragAcceptFiles.restype = None
    shell.DragQueryFileW.argtypes = (wt.HANDLE, wt.UINT, wt.LPWSTR, wt.UINT)
    shell.DragQueryFileW.restype = wt.UINT
    shell.DragFinish.argtypes = (wt.HANDLE,)
    shell.DragFinish.restype = None
    controls.SetWindowSubclass.argtypes = (wt.HWND, callback_type, word, word)
    controls.SetWindowSubclass.restype = wt.BOOL
    controls.RemoveWindowSubclass.argtypes = (wt.HWND, callback_type, word)
    controls.RemoveWindowSubclass.restype = wt.BOOL
    controls.DefSubclassProc.argtypes = (wt.HWND, wt.UINT, word, signed_word)
    controls.DefSubclassProc.restype = signed_word
    wm_dropfiles = 0x0233
    wm_ncdestroy = 0x0082

    @callback_type
    def receive(hwnd, message, wparam, lparam, subclass_id, _data):
        if message == wm_dropfiles:
            try:
                paths = []
                for index in range(shell.DragQueryFileW(wparam, 0xFFFFFFFF, None, 0)):
                    size = shell.DragQueryFileW(wparam, index, None, 0) + 1
                    buffer = ct.create_unicode_buffer(size)
                    if shell.DragQueryFileW(wparam, index, buffer, size):
                        paths.append(buffer.value)
                if paths:
                    root.after_idle(on_drop, paths)
            finally:
                shell.DragFinish(wparam)
            return 0
        if message == wm_ncdestroy:
            controls.RemoveWindowSubclass(hwnd, receive, subclass_id)
        return controls.DefSubclassProc(hwnd, message, wparam, lparam)

    root.update_idletasks()
    hwnd = int(root.wm_frame(), 0)
    if not controls.SetWindowSubclass(hwnd, receive, 1, 0):
        raise OSError("Could not register the Windows file drop handler")
    root.windows_drop_callback = receive  # keep the native callback alive until the window closes
    shell.DragAcceptFiles(hwnd, True)
