from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import PlayerBitmap

MAX_OBJECT_ID = 2_000_000


def _byte_index(object_id: int) -> tuple[int, int]:
    if object_id <= 0 or object_id > MAX_OBJECT_ID:
        raise ValueError("object id out of supported bitmap range")
    bit = object_id - 1
    return bit // 8, bit % 8


def ensure_bitmap(db: Session, user_id: int) -> PlayerBitmap:
    bitmap = db.scalar(select(PlayerBitmap).where(PlayerBitmap.user_id == user_id))
    if bitmap is None:
        bitmap = PlayerBitmap(user_id=user_id, bits=b"")
        db.add(bitmap)
        db.flush()
    return bitmap


def has_object(db: Session, user_id: int, object_id: int) -> bool:
    bitmap = ensure_bitmap(db, user_id)
    index, offset = _byte_index(object_id)
    if index >= len(bitmap.bits):
        return False
    return bool(bitmap.bits[index] & (1 << offset))


def set_object(db: Session, user_id: int, object_id: int) -> bool:
    bitmap = ensure_bitmap(db, user_id)
    index, offset = _byte_index(object_id)
    bits = bytearray(bitmap.bits)
    if index >= len(bits):
        bits.extend(b"\x00" * (index + 1 - len(bits)))
    was_set = bool(bits[index] & (1 << offset))
    bits[index] |= 1 << offset
    bitmap.bits = bytes(bits)
    return not was_set


def unset_object(db: Session, user_id: int, object_id: int) -> bool:
    bitmap = ensure_bitmap(db, user_id)
    index, offset = _byte_index(object_id)
    if index >= len(bitmap.bits):
        return False
    bits = bytearray(bitmap.bits)
    was_set = bool(bits[index] & (1 << offset))
    bits[index] &= ~(1 << offset)
    while bits and bits[-1] == 0:
        bits.pop()
    bitmap.bits = bytes(bits)
    return was_set


def discovered_ids_from_bitmap(bits: bytes) -> list[int]:
    ids: list[int] = []
    for byte_index, value in enumerate(bits):
        if value == 0:
            continue
        for bit in range(8):
            if value & (1 << bit):
                object_id = byte_index * 8 + bit + 1
                if object_id <= MAX_OBJECT_ID:
                    ids.append(object_id)
    return ids


def bitmap_difference_ids(source_bits: bytes, excluded_bits: bytes) -> list[int]:
    ids: list[int] = []
    max_len = max(len(source_bits), len(excluded_bits))
    for byte_index in range(max_len):
        source_value = source_bits[byte_index] if byte_index < len(source_bits) else 0
        excluded_value = excluded_bits[byte_index] if byte_index < len(excluded_bits) else 0
        value = source_value & ~excluded_value
        if value == 0:
            continue
        for bit in range(8):
            if value & (1 << bit):
                object_id = byte_index * 8 + bit + 1
                if object_id <= MAX_OBJECT_ID:
                    ids.append(object_id)
    return ids
