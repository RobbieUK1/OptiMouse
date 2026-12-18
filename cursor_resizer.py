"""Build an XCursor theme containing a real raster image at a requested size.

Hyprland can select a cursor image at the requested nominal size but cannot
invent missing raster sizes. This module adds a scaled image size to each cursor
file while preserving the source frames, animation timing and mouse hotspots.
It never changes a live cursor; callers invoke hyprctl only after preparation.
"""
import hashlib
import json
import os
import re
import stat
import struct
import tempfile
from pathlib import Path

IMAGE_TYPE = 0xFFFD0002
MAX_IMAGES = 4096
MAX_PIXELS = 4_000_000
# Cursor themes are installed files of any origin. Adwaita's largest cursor is
# under 5 MB and its whole theme under 12 MB, so real themes fit easily.
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_THEME_BYTES = 128 * 1024 * 1024


def read_cursor(path, limit=MAX_FILE_BYTES):
    """Read a cursor file, or return None if it is too large or not a file.

    The size is checked before reading, and the read is bounded too in case the
    file grows meanwhile. Opening without blocking keeps a pipe from hanging it.
    """
    with open(path, 'rb', opener=lambda name, flags:
              os.open(name, flags | os.O_NONBLOCK)) as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            return None
        raw = handle.read(limit + 1)
    return raw if len(raw) <= limit else None


def _frames(raw):
    """Return valid XCursor image frames in TOC order, or an empty list."""
    if len(raw) < 16 or raw[:4] != b'Xcur':
        return []
    header, _, count = struct.unpack_from('<III', raw, 4)
    if header != 16 or not 0 < count <= MAX_IMAGES or 16 + count * 12 > len(raw):
        return []
    frames = []
    # Images that don't overlap can't hold more pixels than the file does, so
    # a file that lists one image many times is rejected.
    remaining = len(raw) // 4
    for index in range(count):
        kind, nominal, offset = struct.unpack_from('<III', raw, 16 + index * 12)
        if kind != IMAGE_TYPE:
            continue
        if offset < 16 + 12 * count or offset + 36 > len(raw):
            return []
        (chunk_header, chunk_type, subtype, frame_version, w, h,
         xhot, yhot, delay) = struct.unpack_from('<9I', raw, offset)
        start = offset + chunk_header
        if (chunk_type != IMAGE_TYPE or subtype != nominal
                or chunk_header < 36 or frame_version != 1
                or not w or not h or w * h > MAX_PIXELS
                or xhot >= w or yhot >= h
                or w * h > remaining
                or start + w * h * 4 > len(raw)):
            return []
        remaining -= w * h
        frames.append((nominal, w, h, xhot, yhot, delay,
                       memoryview(raw)[start:start + w * h * 4]))
    return frames


def _visible_height(pixels, width, height, threshold=16):
    """Height of the drawn shape, ignoring transparent cursor margins."""
    first = height
    last = -1
    for y in range(height):
        row = y * width * 4
        for x in range(width):
            if pixels[row + x * 4 + 3] >= threshold:
                first = min(first, y)
                last = y
                break
    return max(0, last - first + 1)


def _reference_coverage(directory, desired):
    """How much of nominal cursor size the visible arrow actually occupies."""
    for name in ('left_ptr', 'default', 'arrow'):
        path = directory / name
        if not path.is_file():
            continue
        try:
            frames = _frames(read_cursor(path) or b'')
        except OSError:
            continue
        if not frames:
            continue
        nominal = min({f[0] for f in frames},
                      key=lambda size: (abs(size - desired), -size))
        chosen = next(f for f in frames if f[0] == nominal)
        drawn = _visible_height(chosen[6], chosen[1], chosen[2])
        if drawn:
            # Avoid pathological image files growing unreasonably large.
            return max(0.5, min(2.0, drawn / nominal))
    return 1.0


def scale_cursor_file(raw, desired, coverage=1.0):
    """Build images whose visible arrow height tracks the slider number.

    Each generated file contains only images marked with the requested XCursor
    nominal size. Source cursor files remain untouched. Existing animation
    frames are preserved, with proportionately scaled hotspots and delays.
    """
    desired = int(desired)
    if not 8 <= desired <= 256:
        return raw
    frames = _frames(raw)
    if not frames:
        return raw
    nearest = min({f[0] for f in frames},
                  key=lambda size: (abs(size - desired), -size))
    ratio = desired / (nearest * coverage)
    frames = [(max(1, round(f[1] * ratio)), max(1, round(f[2] * ratio)), *f[1:])
              for f in frames if f[0] == nearest]
    # Check every frame, and what they add up to, before drawing any of them.
    if (any(f[0] * f[1] > MAX_PIXELS or f[0] > 2048 or f[1] > 2048 for f in frames)
            or sum(f[0] * f[1] * 4 for f in frames) > MAX_FILE_BYTES):
        return raw
    new_chunks = []
    for new_w, new_h, w, h, xhot, yhot, delay, src in frames:
        resized = bytearray(new_w * new_h * 4)
        for y in range(new_h):
            sy = min(h - 1, (y * h) // new_h)
            dst_row = y * new_w * 4
            src_row = sy * w * 4
            for x in range(new_w):
                sx = min(w - 1, (x * w) // new_w)
                so = src_row + sx * 4
                do = dst_row + x * 4
                resized[do:do + 4] = src[so:so + 4]
        new_x = min(new_w - 1, max(0, round(xhot * ratio)))
        new_y = min(new_h - 1, max(0, round(yhot * ratio)))
        header = struct.pack('<9I', 36, IMAGE_TYPE, desired, 1,
                             new_w, new_h, new_x, new_y, delay)
        new_chunks.append(header + bytes(resized))

    count = len(new_chunks)
    position = 16 + count * 12
    toc = []
    for chunk in new_chunks:
        toc.append(struct.pack('<III', IMAGE_TYPE, desired, position))
        position += len(chunk)
    version = struct.unpack_from('<I', raw, 8)[0]
    return (struct.pack('<4sIII', b'Xcur', 16, version, count)
            + b''.join(toc) + b''.join(new_chunks))


def cursor_visible_height(theme, nominal_size, icons):
    """Measure alpha-bounded arrow height in the generated cursor artwork."""
    folder = Path(icons) / theme / 'cursors'
    for name in ('left_ptr', 'default', 'arrow'):
        path = folder / name
        if not path.is_file():
            continue
        try:
            frames = _frames(read_cursor(path) or b'')
        except OSError:
            continue
        nearest = sorted(frames, key=lambda frame:
                         (abs(frame[0] - nominal_size), -frame[0]))
        if nearest:
            frame = nearest[0]
            drawn = _visible_height(frame[6], frame[1], frame[2])
            if drawn:
                return drawn
    return None


def find_xcursor_theme(name, icon_dirs):
    if not re.fullmatch(r'[A-Za-z0-9_.+-]{1,128}', name or ''):
        return None
    for root in icon_dirs:
        directory = Path(root) / name / 'cursors'
        if directory.is_dir() and any(directory.iterdir()):
            return directory
    return None


def is_generated_theme(directory):
    """Whether OptiMouse made this theme folder. Links are never OptiMouse's."""
    if directory.is_symlink() or not directory.is_dir():
        return False
    if any((directory / name).is_file()
           for name in ('.optimouse-cache.json', '.optimouse-size-cache.json')):
        return True
    try:
        index = read_cursor(directory / 'index.theme', 4096) or b''
    except OSError:
        return False
    return any(line.startswith(b'Name=OptiMouse') for line in index.splitlines())


def claim_theme(target, marker, index):
    """Prepare a theme folder for drawing, refusing one that isn't OptiMouse's.

    The old marker goes first: a failed build must never look complete later.
    """
    cursors = target / 'cursors'
    if ((os.path.lexists(target) and not is_generated_theme(target))
            or cursors.is_symlink()):
        raise RuntimeError(f'{target} was not made by OptiMouse. Move it and try again.')
    cursors.mkdir(parents=True, exist_ok=True)
    marker.unlink(missing_ok=True)
    (target / 'index.theme').unlink(missing_ok=True)
    (target / 'index.theme').write_text(index)
    return cursors


def convert_cursors(source, destination, convert):
    """Write a converted copy of each cursor; return the names left out.

    Files that are too large, unreadable or not files are left out, and so is
    whatever exceeds the limit for a whole theme. The desktop then takes those
    pointers from the theme this one inherits from.
    """
    skipped = []
    remaining = MAX_THEME_BYTES
    for entry in sorted(source.iterdir(), key=lambda p: p.name):
        output = destination / entry.name
        output.unlink(missing_ok=True)
        if entry.is_symlink() and not os.path.isabs(os.readlink(entry)):
            output.symlink_to(os.readlink(entry))
            continue
        try:
            raw = read_cursor(entry, min(MAX_FILE_BYTES, remaining))
        except OSError:
            raw = None
        if raw is None:
            skipped.append(entry.name)
            continue
        remaining -= len(raw)
        output.write_bytes(convert(raw))
    return skipped


def is_complete(source, destination, skipped):
    """Whether every source cursor was converted or deliberately left out."""
    return all(entry.name in skipped or os.path.lexists(destination / entry.name)
               for entry in source.iterdir())


def sized_theme(name, size, icons, icon_dirs):
    """Return (theme_name, resized). Leave unsupported hyprcursor-only themes intact."""
    size = max(16, min(128, int(size)))
    source = find_xcursor_theme(name, icon_dirs)
    if source is None:
        return name, False
    output_name = 'OptiMouse-VisualSized-' + name + '-' + str(size)
    target = Path(icons) / output_name
    destination = target / 'cursors'
    marker = target / '.optimouse-size-cache.json'
    items = sorted(source.iterdir(), key=lambda p: p.name)
    signature = hashlib.sha256(json.dumps([
        (p.name, p.stat().st_size, p.stat().st_mtime_ns) if p.exists()
        else (p.name, 'broken') for p in items
    ], separators=(',', ':')).encode()).hexdigest()
    try:
        metadata = json.loads(marker.read_text())
        if (metadata.get('source') == str(source)
                and metadata.get('signature') == signature
                and metadata.get('size') == size
                and (target / 'index.theme').is_file()
                and is_complete(source, destination, metadata.get('skipped', ()))):
            return output_name, True
    except (OSError, ValueError, TypeError, AttributeError):
        pass

    claim_theme(target, marker,
                '[Icon Theme]\nName=OptiMouse Visible Sized ' + str(size) +
                '\nComment=Pre-rendered cursor size from ' + name +
                '\nInherits=' + name + '\n')
    coverage = _reference_coverage(source, size)
    skipped = convert_cursors(source, destination,
                              lambda raw: scale_cursor_file(raw, size, coverage))
    fd, tmp = tempfile.mkstemp(prefix='.optimouse-size-', dir=target)
    try:
        with os.fdopen(fd, 'w') as handle:
            json.dump({'source':str(source),'size':size,'signature':signature,
                       'skipped':skipped}, handle)
            handle.write('\n')
        os.replace(tmp, marker)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return output_name, True
