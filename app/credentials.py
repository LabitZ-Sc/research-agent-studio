"""User-bound Windows DPAPI credential file. Other hosts use environment keys."""

import ctypes
import os
import tempfile
from pathlib import Path
from ctypes import wintypes


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def crypt(data, decrypt=False):
    if os.name != "nt":
        raise ValueError("非 Windows 环境请通过 SCHOLAR_API_KEY 环境变量配置密钥")
    buffer = ctypes.create_string_buffer(data)
    incoming = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    outgoing = Blob()
    library = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    fn = library.CryptUnprotectData if decrypt else library.CryptProtectData
    fn.argtypes = [
        ctypes.POINTER(Blob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(Blob),
    ]
    fn.restype = wintypes.BOOL
    if not fn(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing)):
        raise ValueError("Windows 密钥保护失败，请在原 Windows 用户下重新保存密钥")
    try:
        return ctypes.string_at(outgoing.data, outgoing.size)
    finally:
        kernel.LocalFree(outgoing.data)


def save(directory, key):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / "api-key.dpapi"
    data = crypt(key.encode())
    fd, path = tempfile.mkstemp(prefix="credential-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(path, target)
    finally:
        if Path(path).exists():
            Path(path).unlink()


def read(directory):
    target = Path(directory) / "api-key.dpapi"
    # A saved empty credential explicitly clears any older environment fallback.
    if target.exists():
        return crypt(target.read_bytes(), True).decode()
    return os.environ.get("SCHOLAR_API_KEY", "").strip()
