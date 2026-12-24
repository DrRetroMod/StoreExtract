"""Uniform random-access views over files, slices, in-memory data and lazily
decrypted regions.

Everything the scanner touches is a Blob, so a ROM can be found the same way
whether it sits in a plain file, inside a disc image, inside a decrypted Switch
section, or inside data decompressed a moment ago.
"""
from __future__ import annotations

import io
import mmap
import os
from typing import Iterator, Optional, Tuple

CHUNK = 16 * 1024 * 1024


class Blob:
    """Random-access read-only byte source."""

    name: str = ""
    parent: Optional["Blob"] = None
    size: int = 0

    # -- core interface ---------------------------------------------------
    def read(self, off: int = 0, n: Optional[int] = None) -> bytes:
        raise NotImplementedError

    # -- helpers ------------------------------------------------------------
    def __len__(self) -> int:
        return self.size

    def data(self) -> bytes:
        """Whole content as bytes (only call on reasonably small blobs)."""
        return self.read(0, self.size)

    def find(self, sub: bytes, start: int = 0, end: Optional[int] = None) -> int:
        end = self.size if end is None else min(end, self.size)
        overlap = len(sub) - 1
        pos = start
        while pos < end:
            chunk = self.read(pos, min(CHUNK, end - pos) + overlap)
            i = chunk.find(sub)
            if i != -1 and pos + i + len(sub) <= end:
                return pos + i
            pos += CHUNK
        return -1

    def iter_find(self, sub: bytes, start: int = 0, end: Optional[int] = None,
                  limit: int = 1 << 30) -> Iterator[int]:
        pos, found = start, 0
        while found < limit:
            i = self.find(sub, pos, end)
            if i < 0:
                return
            yield i
            found += 1
            pos = i + 1

    def chunks(self, overlap: int = 0, chunk: int = CHUNK) -> Iterator[Tuple[int, bytes]]:
        pos = 0
        while pos < self.size:
            yield pos, self.read(pos, chunk + overlap)
            pos += chunk

    def slice(self, off: int, size: int, name: str = "") -> "Blob":
        size = max(0, min(size, self.size - off))
        return SliceBlob(self, off, size, name)

    def u8(self, off: int) -> int:
        return self.read(off, 1)[0]

    def u16be(self, off: int) -> int:
        return int.from_bytes(self.read(off, 2), "big")

    def u32be(self, off: int) -> int:
        return int.from_bytes(self.read(off, 4), "big")

    def u32le(self, off: int) -> int:
        return int.from_bytes(self.read(off, 4), "little")

    def u64le(self, off: int) -> int:
        return int.from_bytes(self.read(off, 8), "little")

    def u64be(self, off: int) -> int:
        return int.from_bytes(self.read(off, 8), "big")

    # -- provenance --------------------------------------------------------
    def chain(self) -> list:
        out, b = [], self
        while b is not None:
            if b.name:
                out.append(b.name)
            b = b.parent
        return list(reversed(out))

    def display_path(self) -> str:
        return " › ".join(self.chain())

    @property
    def basename(self) -> str:
        return self.name.replace("\\", "/").rsplit("/", 1)[-1]

    @property
    def ext(self) -> str:
        n = self.basename
        return n.rsplit(".", 1)[-1].lower() if "." in n else ""

    def fs_path(self) -> Optional[str]:
        b = self
        while b is not None:
            if isinstance(b, FileBlob):
                return b.path
            b = b.parent
        return None

    def depth(self) -> int:
        d, b = 0, self.parent
        while b is not None:
            d += 1
            b = b.parent
        return d

    def open(self) -> "BlobIO":
        return BlobIO(self)


class BytesBlob(Blob):
    def __init__(self, data, name: str = "", parent: Optional[Blob] = None):
        self._d = data if isinstance(data, (bytes, bytearray, memoryview)) else bytes(data)
        if isinstance(self._d, memoryview):
            self._d = self._d.tobytes()
        self.size = len(self._d)
        self.name = name
        self.parent = parent

    def read(self, off=0, n=None):
        if n is None:
            n = self.size - off
        return bytes(self._d[off:off + n])

    def data(self):
        return bytes(self._d)

    def find(self, sub, start=0, end=None):
        return self._d.find(sub, start, self.size if end is None else end)

    def chunks(self, overlap=0, chunk=CHUNK):
        if self.size <= chunk:
            yield 0, bytes(self._d)
        else:
            yield from super().chunks(overlap, chunk)


class FileBlob(Blob):
    def __init__(self, path: str, name: Optional[str] = None):
        self.path = path
        self.name = name if name is not None else path
        self.parent = None
        self._f = open(path, "rb")
        self.size = os.fstat(self._f.fileno()).st_size
        self._mm = None
        if self.size:
            try:
                self._mm = mmap.mmap(self._f.fileno(), 0, access=mmap.ACCESS_READ)
            except (OSError, ValueError):
                self._mm = None

    def read(self, off=0, n=None):
        if n is None:
            n = self.size - off
        if off >= self.size or n <= 0:
            return b""
        if self._mm is not None:
            return self._mm[off:off + n]
        self._f.seek(off)
        return self._f.read(n)

    def find(self, sub, start=0, end=None):
        if self._mm is None:
            return super().find(sub, start, end)
        return self._mm.find(sub, start, self.size if end is None else end)

    def close(self):
        try:
            if self._mm is not None:
                self._mm.close()
            self._f.close()
        except Exception:
            pass


class TempFileBlob(FileBlob):
    """A file unpacked to the temporary folder: opened only while it's read, so
    an archive with thousands of files doesn't run out of open files."""

    def __init__(self, path: str, name: Optional[str] = None):
        self.path = path
        self.name = name if name is not None else path
        self.parent = None
        self.size = os.path.getsize(path)
        self._f = self._mm = None

    def _open(self):
        if self._f is None:
            parent, name = self.parent, self.name
            FileBlob.__init__(self, self.path, name)
            self.parent = parent

    def read(self, off=0, n=None):
        self._open()
        return FileBlob.read(self, off, n)

    def find(self, sub, start=0, end=None):
        self._open()
        return FileBlob.find(self, sub, start, end)

    def close(self):
        if self._f is not None:
            FileBlob.close(self)
            self._f = self._mm = None


class SliceBlob(Blob):
    def __init__(self, parent: Blob, off: int, size: int, name: str = ""):
        # Reads go straight to the blob that holds the bytes. Taken from the
        # parent's own root, not by walking .parent: containers re-point .parent
        # afterwards to show where a blob came from (an NCA section's parent is
        # the encrypted NCA, but its bytes come from the decrypted view).
        if isinstance(parent, SliceBlob):
            self._root, self._root_off = parent._root, parent._root_off + off
        else:
            self._root, self._root_off = parent, off
        # Collapse unnamed slices of slices for the provenance chain.
        while isinstance(parent, SliceBlob) and not name:
            off += parent.off
            parent = parent.parent
        self.parent = parent
        self.off = off
        self.size = size
        self.name = name

    def load(self, limit: int):
        """Keep the bytes in memory while this piece is searched, if reading it
        means decrypting it. Returns a function that lets go of them, or None."""
        root, off = self._root, self._root_off
        if self.size > limit or isinstance(root, (FileBlob, BytesBlob)):
            return None
        data = root.read(off, self.size)
        if len(data) != self.size:
            return None
        self._root, self._root_off = BytesBlob(data), 0

        def unload():
            self._root, self._root_off = root, off
        return unload

    def read(self, off=0, n=None):
        if n is None:
            n = self.size - off
        n = max(0, min(n, self.size - off))
        if n == 0:
            return b""
        return self._root.read(self._root_off + off, n)

    def find(self, sub, start=0, end=None):
        end = self.size if end is None else min(end, self.size)
        if isinstance(self._root, (FileBlob, BytesBlob)):
            i = self._root.find(sub, self._root_off + start, self._root_off + end)
            return -1 if i < 0 else i - self._root_off
        return super().find(sub, start, end)


class TransformBlob(Blob):
    """A blob whose content is produced lazily by a block function.

    ``block_fn(block_index) -> bytes`` returns the plaintext of one fixed-size
    block; used for on-the-fly decryption (AES-CTR, Wii clusters, XOR ciphers).
    """

    def __init__(self, size: int, block_size: int, block_fn, name: str = "",
                 parent: Optional[Blob] = None, cache: int = 8):
        self.size = size
        self.block_size = block_size
        self.block_fn = block_fn
        self.name = name
        self.parent = parent
        self._cache = {}
        self._order = []
        self._cache_max = cache

    def _block(self, i):
        b = self._cache.get(i)
        if b is None:
            b = self.block_fn(i)
            self._cache[i] = b
            self._order.append(i)
            if len(self._order) > self._cache_max:
                self._cache.pop(self._order.pop(0), None)
        return b

    def read(self, off=0, n=None):
        if n is None:
            n = self.size - off
        n = max(0, min(n, self.size - off))
        if n == 0:
            return b""
        bs = self.block_size
        first, last = off // bs, (off + n - 1) // bs
        if last - first > self._cache_max:
            parts = [self.block_fn(i) for i in range(first, last + 1)]
        else:
            parts = [self._block(i) for i in range(first, last + 1)]
        buf = b"".join(parts)
        s = off - first * bs
        return buf[s:s + n]


class BlobIO(io.RawIOBase):
    """File-like adapter so stdlib modules (zipfile, tarfile) can read Blobs."""

    def __init__(self, blob: Blob):
        self.blob = blob
        self.pos = 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        if whence == 0:
            self.pos = off
        elif whence == 1:
            self.pos += off
        else:
            self.pos = self.blob.size + off
        return self.pos

    def readinto(self, b):
        data = self.blob.read(self.pos, len(b))
        n = len(data)
        b[:n] = data
        self.pos += n
        return n

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.blob.size - self.pos
        data = self.blob.read(self.pos, n)
        self.pos += len(data)
        return data
