"""Photo reading: what the file says about itself, and its text when an OCR
reader is installed.

A photo carries metadata (camera, dates, orientation) inside its own bytes,
which this module reads with the standard library alone. The text in the photo
needs OCR, so it is read with the tesseract command when that program is
installed. When it is not, the answer still carries the metadata and says
plainly that the text could not be read. Nothing is guessed and nothing is
written except a temporary copy that is deleted in the same block.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from .reader import Document, number_tokens

_TESSERACT = "tesseract"


def _dimensions(data: bytes, kind: str) -> tuple[int | None, int | None]:
    """Read width and height from the image header, where the format allows it."""
    try:
        if kind == "png" and data[:8] == b"\x89PNG\r\n\x1a\n":
            import struct

            width, height = struct.unpack(">II", data[16:24])
            return width, height
        if kind == "gif" and data[:6] in (b"GIF87a", b"GIF89a"):
            width, height = int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")
            return width, height
        if kind == "bmp" and data[:2] == b"BM":
            width = int.from_bytes(data[18:22], "little", signed=True)
            height = int.from_bytes(data[22:26], "little", signed=True)
            return abs(width), abs(height)
        if kind == "jpeg":
            index = 2
            while index < len(data) - 9:
                if data[index] != 0xFF:
                    index += 1
                    continue
                marker = data[index + 1 : index + 2]
                if marker in (b"\x01", b"\xff") or 0xD0 <= marker[0] <= 0xD7:
                    index += 2
                    continue
                length = int.from_bytes(data[index + 2 : index + 4], "big")
                if marker in (b"\xc0", b"\xc1", b"\xc2", b"\xc3", b"\xc5", b"\xc6", b"\xc7",
                              b"\xc9", b"\xca", b"\xcb", b"\xcd", b"\xce", b"\xcf"):
                    height = int.from_bytes(data[index + 5 : index + 7], "big")
                    width = int.from_bytes(data[index + 7 : index + 9], "big")
                    return width, height
                index += 2 + length
    except Exception:
        return None, None
    return None, None


def _read_ifd(tiff: bytes, offset: int, endian: str) -> dict[int, object]:
    """Read one image file directory of a TIFF block."""
    tags: dict[int, object] = {}
    if offset + 2 > len(tiff):
        return tags
    try:
        count = int.from_bytes(tiff[offset : offset + 2], endian)
        for position in range(count):
            entry = offset + 2 + position * 12
            if entry + 12 > len(tiff):
                break
            tag = int.from_bytes(tiff[entry : entry + 2], endian)
            type_id = int.from_bytes(tiff[entry + 2 : entry + 4], endian)
            number = int.from_bytes(tiff[entry + 4 : entry + 8], endian)
            value_field = tiff[entry + 8 : entry + 12]
            size = _TYPE_SIZE.get(type_id, 1) * number
            if size <= 4:
                raw = value_field[:size]
            else:
                value_offset = int.from_bytes(value_field, endian)
                raw = tiff[value_offset : value_offset + size]
            tags[tag] = _decode_tiff(type_id, raw, endian)
    except Exception:
        pass
    return tags


def _tiff_values(tiff: bytes, endian: str) -> dict[int, object]:
    """Read the tags of the first IFD of a TIFF block."""
    if len(tiff) < 8:
        return {}
    try:
        if tiff[:2] == b"II":
            order = "little"
        elif tiff[:2] == b"MM":
            order = "big"
        else:
            return {}
        if int.from_bytes(tiff[2:4], order) != 42:
            return {}
        return _read_ifd(tiff, int.from_bytes(tiff[4:8], order), order)
    except Exception:
        return {}


_TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 8, 10: 8}


def _decode_tiff(type_id: int, raw: bytes, endian: str) -> object:
    try:
        if type_id == 2:  # ASCII
            return raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")
        if type_id == 3:  # SHORT
            return [int.from_bytes(raw[i : i + 2], endian) for i in range(0, len(raw) - 1, 2)]
        if type_id == 4:  # LONG
            return [int.from_bytes(raw[i : i + 4], endian) for i in range(0, len(raw) - 3, 4)]
        if type_id == 5:  # RATIONAL
            return [
                (int.from_bytes(raw[i : i + 4], endian), int.from_bytes(raw[i + 4 : i + 8], endian))
                for i in range(0, len(raw) - 7, 8)
            ]
        if type_id == 1:
            return list(raw)
        if type_id == 7:
            return raw
    except Exception:
        return None
    return None


def _exif_tags(tiff: bytes) -> dict[int, object]:
    """Read the IFD0 tags and the Exif sub-directory a camera writes.

    The date a photo was taken is not in the first directory; it points to a
    second one, so the two are merged and the second wins on a shared tag.
    """
    if tiff[:2] == b"II":
        order = "little"
    elif tiff[:2] == b"MM":
        order = "big"
    else:
        return {}
    try:
        first = _tiff_values(tiff, order)
        pointer = first.get(0x8769)
        if isinstance(pointer, list):
            pointer = pointer[0] if pointer else None
        if isinstance(pointer, int):
            second = _read_ifd(tiff, pointer, order)
            merged = dict(second)
            merged.update({tag: value for tag, value in first.items() if tag not in second})
            return merged
        return first
    except Exception:
        return {}


def _jpeg_exif(data: bytes) -> dict[int, object]:
    """Pull the useful tags out of a JPEG's APP1 EXIF block."""
    if data[:2] != b"\xff\xd8":
        return {}
    index = 2
    while index < len(data) - 4:
        if data[index] != 0xFF:
            index += 1
            continue
        marker = data[index + 1 : index + 2]
        if marker == b"\xe1":
            length = int.from_bytes(data[index + 2 : index + 4], "big")
            payload = data[index + 4 : index + 2 + length]
            if payload[:6] == b"Exif\x00\x00":
                return _exif_tags(payload[6:])
        if marker == b"\xda":
            break  # image data starts; no more metadata segments
        if marker in (b"\xd8", b"\x01") or 0xD0 <= marker[0] <= 0xD7:
            index += 2
            continue
        length = int.from_bytes(data[index + 2 : index + 4], "big")
        index += 2 + length
    return {}


def _exif_notes(tags: dict[int, object]) -> list[str]:
    """Turn the tags a camera writes into a few plain lines."""
    if not tags:
        return []
    lines: list[str] = []
    make = tags.get(0x010F)
    model = tags.get(0x0110)
    if make or model:
        lines.append(f"Camera: {make or ''} {model or ''}".strip())
    taken = tags.get(0x9003) or tags.get(0x0132)
    if isinstance(taken, list) and taken:
        taken = taken[0]
    if isinstance(taken, bytes):
        taken = taken.decode("utf-8", errors="replace")
    if isinstance(taken, str) and len(taken) >= 10:
        # EXIF writes 2027:01:01 10:00:00; a date reads better with dashes.
        if taken[4:5] == ":" and taken[7:8] == ":":
            taken = taken.replace(":", "-", 2)
        lines.append(f"Taken: {taken}")
    orientation = tags.get(0x0112)
    if isinstance(orientation, list) and orientation:
        orientation = orientation[0]
    if orientation in (5, 6, 7, 8):
        lines.append("The photo is stored sideways; the viewer needs to rotate it.")
    return lines


def _ocr(data: bytes, suffix: str) -> tuple[str | None, str | None]:
    """Read the text in an image with tesseract, using a temp file that is removed."""
    if shutil.which(_TESSERACT) is None:
        return None, "The OCR reader (tesseract) is not installed here, so the text in this photo could not be read."
    try:
        with tempfile.TemporaryDirectory(prefix="qf-photo-") as directory:
            path = Path(directory) / f"image{suffix}"
            path.write_bytes(data)
            result = subprocess.run(
                [_TESSERACT, str(path), "stdout", "-l", "eng"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=120,
                check=False,
            )
    except (OSError, subprocess.SubprocessError):
        return None, "The OCR reader could not be run, so the text in this photo could not be read."
    if result.returncode != 0:
        return None, "The OCR reader could not read this photo, so its text is not available."
    text = result.stdout.decode("utf-8", errors="replace")
    return text, None


def _suffix(kind: str) -> str:
    return {
        "jpeg": ".jpg",
        "png": ".png",
        "gif": ".gif",
        "bmp": ".bmp",
        "tiff": ".tif",
        "webp": ".webp",
    }.get(kind, ".img")


def _image_kind(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:2] == b"BM":
        return "bmp"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return ""


def read_image(data: bytes, name: str) -> Document:
    """Read a photo's metadata and, when an OCR reader exists, its text."""
    kind = _image_kind(data)
    document = Document(kind="photo", name=name, size_bytes=len(data))
    if not kind:
        document.refusal = (
            "This file is not a photo this reader knows. "
            "Try one of these: CSV (.csv), Excel (.xlsx), Word (.docx), PDF (.pdf) or a photo "
            "(.jpg, .jpeg, .png, .tif, .tiff, .bmp, .webp)."
        )
        return document

    notes: list[str] = [f"Photo type: {kind}."]
    width, height = _dimensions(data, kind)
    if width and height:
        notes.append(f"Size: {width} by {height} pixels.")
    else:
        notes.append("Size: not reported by this reader for this format.")

    try:
        exif = _jpeg_exif(data) if kind == "jpeg" else {}
    except Exception:
        exif = {}
        notes.append("The camera metadata could not be read from this file.")
    for line in _exif_notes(exif):
        notes.append(line)
    if kind == "jpeg" and not exif:
        notes.append("No camera metadata was found in this file.")

    text, ocr_note = _ocr(data, _suffix(kind))
    if ocr_note:
        notes.append(ocr_note)
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if text is not None and not lines:
        notes.append("The OCR reader found no readable text in this photo.")
    elif lines:
        notes.append("Text in the photo was read by the OCR reader.")

    document.lines = lines
    document.numbers = number_tokens(lines)
    document.notes = notes
    return document