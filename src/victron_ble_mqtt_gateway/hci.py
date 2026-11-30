"""Read-only Linux HCI transport and LE advertising event framing."""

from __future__ import annotations

import ctypes
import errno
import os
import socket
import struct
from dataclasses import dataclass
from pathlib import Path

AF_BLUETOOTH = 31
BTPROTO_HCI = 1
SOL_HCI = 0
HCI_FILTER = 2
HCI_EVENT_PACKET = 0x04
LE_META_EVENT = 0x3E
MAX_HCI_EVENT_SIZE = 258  # H4 packet type, event code, length, up to 255 bytes.
HCI_EVENT_FILTER = struct.pack("=IIIH2x", 1 << HCI_EVENT_PACKET, 0, 1 << (LE_META_EVENT - 32), 0)


def open_raw_socket(controller: int) -> int:
    # Venus OS Python builds may lack AF_BLUETOOTH support in socket.bind().
    libc = ctypes.CDLL(None, use_errno=True)
    libc.socket.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_int)
    libc.bind.argtypes = (ctypes.c_int, ctypes.c_void_p, ctypes.c_uint)
    libc.setsockopt.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint)
    libc.getsockopt.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint))

    def check(result: int, operation: str) -> int:
        if result < 0:
            error_number = ctypes.get_errno()
            raise OSError(error_number, f"{operation}: {os.strerror(error_number)}")
        return result

    descriptor = check(libc.socket(
        AF_BLUETOOTH, socket.SOCK_RAW | socket.SOCK_NONBLOCK | socket.SOCK_CLOEXEC, BTPROTO_HCI,
    ), "socket")
    try:
        address = struct.pack("=HHH", AF_BLUETOOTH, controller, 0)  # sockaddr_hci, HCI_CHANNEL_RAW
        check(libc.bind(descriptor, address, len(address)), "bind")
        check(libc.setsockopt(descriptor, SOL_HCI, HCI_FILTER, HCI_EVENT_FILTER, len(HCI_EVENT_FILTER)), "setsockopt")
        effective_filter = ctypes.create_string_buffer(len(HCI_EVENT_FILTER))
        filter_size = ctypes.c_uint(len(effective_filter))
        check(libc.getsockopt(descriptor, SOL_HCI, HCI_FILTER, effective_filter, ctypes.byref(filter_size)), "getsockopt")
        # Linux can silently mask LE Meta out of HCI_FILTER for unprivileged clients.
        if (filter_size.value < 12
                or struct.unpack_from("=III", effective_filter) != struct.unpack_from("=III", HCI_EVENT_FILTER)):
            raise PermissionError(errno.EPERM, "LE Meta events unavailable; check CAP_NET_RAW")
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def list_controllers() -> list[int]:
    try:
        entries = Path("/sys/class/bluetooth").iterdir()
        return sorted(int(entry.name[3:]) for entry in entries
                      if entry.name.startswith("hci") and entry.name[3:].isdigit())
    except FileNotFoundError:
        return []


@dataclass(frozen=True)
class AdvertisingReport:
    address: str
    rssi: int | None
    data: bytes
    data_status: int = 0
    fragment_key: tuple[str, int, int, bool] | None = None


def parse_advertising_event(packet: bytes) -> list[AdvertisingReport]:
    if (len(packet) < 5 or packet[0] != HCI_EVENT_PACKET
            or packet[1] != LE_META_EVENT or len(packet) != 3 + packet[2]):
        return []
    subevent, report_count = packet[3:5]
    if subevent not in (0x02, 0x0D):
        return []

    extended = subevent == 0x0D
    reports = []
    offset = 5
    header_size = 24 if extended else 9
    for _ in range(report_count):
        data_start = offset + header_size
        if data_start > len(packet):
            return []
        data_end = data_start + packet[data_start - 1]
        next_offset = data_end if extended else data_end + 1
        if next_offset > len(packet):
            return []
        if extended:
            event_type = int.from_bytes(packet[offset:offset + 2], "little")
            address_type = packet[offset + 2]
            address_bytes = packet[offset + 3:offset + 9]
            sid = packet[offset + 11]
            rssi_byte = packet[offset + 13]
            address = address_bytes[::-1].hex(":")
            data_status = (event_type >> 5) & 0b11
            fragment_key = (address, address_type, sid, bool(event_type & 0x08))
            if address_type in (0, 1, 2, 3) and (sid < 16 or sid == 0xFF):
                reports.append(AdvertisingReport(
                    address, _rssi(rssi_byte), packet[data_start:data_end], data_status, fragment_key,
                ))
        elif (data_end - data_start <= 31 and packet[offset] <= 4
              and packet[offset + 1] in (0, 1, 2, 3)):
            address = packet[offset + 2:offset + 8][::-1].hex(":")
            reports.append(AdvertisingReport(address, _rssi(packet[data_end]), packet[data_start:data_end]))
        offset = next_offset

    return reports if offset == len(packet) else []


def _rssi(value: int) -> int | None:
    rssi = value if value < 128 else value - 256
    return rssi if -127 <= rssi <= 20 else None


def manufacturer_data(data: bytes, company_id: int) -> bytes | None:
    offset = 0
    manufacturer = None
    while offset < len(data):
        length = data[offset]
        if length == 0:
            # Zero terminates the AD structures. Additional padding must also be zero.
            return manufacturer if not any(data[offset:]) else None
        end = offset + length + 1
        if end > len(data):
            return None
        if data[offset + 1] == 0xFF:
            if length < 3:
                return None
            company = int.from_bytes(data[offset + 2:offset + 4], "little")
            if company == company_id and manufacturer is None:
                manufacturer = data[offset + 4:end]
        offset = end
    return manufacturer
