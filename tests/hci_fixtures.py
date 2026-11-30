import struct

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

ADDRESS = "02:00:00:00:00:01"
OTHER_ADDRESS = "02:00:00:00:00:02"
FIXTURE_KEY = bytes(range(16))
COMPANY_ID = 0x02E1


def charger_readout(centivolts=1280, *, counter=8):
    # AC Charger payload: state, error, three voltage/current pairs, temperature and AC current.
    fields = ((3, 8), (0, 8), (centivolts, 13), (25, 11),
              (0x1FFF, 13), (0x7FF, 11), (0x1FFF, 13), (0x7FF, 11), (69, 7), (12, 9))
    cleartext = offset = 0
    for value, bits in fields:
        cleartext |= value << offset
        offset += bits
    cipher = Cipher(algorithms.AES(FIXTURE_KEY), modes.CTR(counter.to_bytes(16, "little")))
    encryptor = cipher.encryptor()
    encrypted = encryptor.update(cleartext.to_bytes(offset // 8, "little")) + encryptor.finalize()
    return struct.pack("<HHBHB", 0x0010, 0xA392, 8, counter, FIXTURE_KEY[0]) + encrypted


def manufacturer_element(payload, company_id=COMPANY_ID):
    return bytes((len(payload) + 3, 0xFF)) + struct.pack("<H", company_id) + payload


def legacy_report(data, address=ADDRESS, rssi=-60):
    address_bytes = bytes.fromhex(address.replace(":", ""))[::-1]
    return struct.pack("<BB6sB", 3, 1, address_bytes, len(data)) + data + struct.pack("<b", rssi)


def extended_report(data, address=ADDRESS, status=0, sid=1, rssi=-59, address_type=1):
    address_bytes = bytes.fromhex(address.replace(":", ""))[::-1]
    return struct.pack("<HB6sBBBbbHB6sB", status << 5, address_type, address_bytes, 1, 0, sid,
                       127, rssi, 0, 0, bytes(6), len(data)) + data


def advertising_event(*reports, subevent=2):
    data = bytes((subevent, len(reports))) + b"".join(reports)
    return bytes((4, 0x3E, len(data))) + data
