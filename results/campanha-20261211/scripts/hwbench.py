# Teste de velocidade do SSD (padrao de acesso do Janas) e da RAM.
# Uso: python -I hwbench.py <arquivo_grande_no_ssd> <saida.json>
# SSD: leituras sem o cache do Windows (FILE_FLAG_NO_BUFFERING), so leitura.
import ctypes
import ctypes.wintypes as wt
import json
import os
import random
import sys
import threading
import time

import numpy as np

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateFileW.restype = wt.HANDLE
k32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID, wt.DWORD, wt.DWORD, wt.HANDLE]
k32.ReadFile.argtypes = [wt.HANDLE, wt.LPVOID, wt.DWORD, ctypes.POINTER(wt.DWORD), wt.LPVOID]
k32.SetFilePointerEx.argtypes = [wt.HANDLE, ctypes.c_longlong, ctypes.POINTER(ctypes.c_longlong), wt.DWORD]
k32.VirtualAlloc.restype = wt.LPVOID
k32.VirtualAlloc.argtypes = [wt.LPVOID, ctypes.c_size_t, wt.DWORD, wt.DWORD]
GENERIC_READ, SHARE_RW, OPEN_EXISTING = 0x80000000, 0x3, 3
NO_BUFFERING = 0x20000000

path, out = sys.argv[1], sys.argv[2]
size = os.path.getsize(path)


def open_direct():
    h = k32.CreateFileW(path, GENERIC_READ, SHARE_RW, None, OPEN_EXISTING, NO_BUFFERING, None)
    if h in (None, wt.HANDLE(-1).value):
        raise OSError(ctypes.get_last_error())
    return h


def worker(block, seq, stop, stats, idx, nthreads):
    h = open_direct()
    buf = k32.VirtualAlloc(None, block, 0x3000, 0x04)
    got = wt.DWORD()
    rnd = random.Random(idx)
    nblocks = size // block - 1
    pos = (nblocks // nthreads) * idx
    n = lat = 0
    while not stop.is_set():
        off = (pos % nblocks) * block if seq else rnd.randrange(nblocks) * block
        pos += 1
        t0 = time.perf_counter()
        k32.SetFilePointerEx(h, off, None, 0)
        k32.ReadFile(h, buf, block, ctypes.byref(got), None)
        lat += time.perf_counter() - t0
        n += 1
        stats[idx] = (n, lat)
    k32.CloseHandle(h)


def ssd(block, threads, seconds, seq=False, slices=0):
    stop = threading.Event()
    stats = [(0, 0.0)] * threads
    ts = [threading.Thread(target=worker, args=(block, seq, stop, stats, i, threads)) for i in range(threads)]
    t0 = time.perf_counter()
    for t in ts:
        t.start()
    series = []
    if slices:
        last = 0
        for _ in range(slices):
            time.sleep(seconds / slices)
            tot = sum(s[0] for s in stats)
            series.append(round((tot - last) * block / (seconds / slices) / 1e9, 2))
            last = tot
    else:
        time.sleep(seconds)
    stop.set()
    for t in ts:
        t.join()
    dt = time.perf_counter() - t0
    n = sum(s[0] for s in stats)
    lat = sum(s[1] for s in stats)
    r = {"bloco_kb": block // 1024, "threads": threads, "sequencial": seq,
         "GB_s": round(n * block / dt / 1e9, 2), "latencia_media_ms": round(lat / max(n, 1) * 1000, 2),
         "leituras": n}
    if series:
        r["GB_s_por_trecho"] = series
    print(json.dumps(r), flush=True)
    return r


def ram(threads, seconds=4, mb=256):
    arrs = [(np.ones(mb * 2 ** 20 // 8), np.empty(mb * 2 ** 20 // 8)) for _ in range(threads)]
    cnt = [0] * threads
    stop = threading.Event()

    def w(i):
        a, b = arrs[i]
        while not stop.is_set():
            np.copyto(b, a)
            cnt[i] += 1

    ts = [threading.Thread(target=w, args=(i,)) for i in range(threads)]
    t0 = time.perf_counter()
    for t in ts:
        t.start()
    time.sleep(seconds)
    stop.set()
    for t in ts:
        t.join()
    dt = time.perf_counter() - t0
    # copia: le mb e escreve mb
    r = {"threads": threads, "copia_GB_s": round(sum(cnt) * 2 * mb * 2 ** 20 / dt / 1e9, 1)}
    print(json.dumps(r), flush=True)
    return r


res = {"arquivo": path, "tamanho_GB": round(size / 1e9, 1), "ssd": [], "ram": []}
res["ssd"].append(ssd(8 << 20, 4, 10, seq=True))           # sequencial grande
for t in (1, 4, 8, 16, 32):                                 # especialistas: ~2 MB espalhados
    res["ssd"].append(ssd(2 << 20, t, 8))
res["ssd"].append(ssd(4096, 1, 6))                          # latencia de 4 KB
res["ssd"].append(ssd(4096, 32, 6))                         # IOPS de 4 KB
res["ssd"].append(ssd(2 << 20, 16, 60, slices=6))           # sustentado 60 s (aquecimento/cache SLC)
for t in (1, 4, 8, 12):
    res["ram"].append(ram(t))
json.dump(res, open(out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
