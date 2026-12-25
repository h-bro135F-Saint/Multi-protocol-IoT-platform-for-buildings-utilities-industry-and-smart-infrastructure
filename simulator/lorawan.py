"""A LoRaWAN 1.0.3 end device: joins over the air, encrypts readings, and obeys and confirms downlinks.

It speaks the real protocol, so ChirpStack treats it like hardware. Only the radio waves are missing.
"""

import os
from dataclasses import dataclass, field

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.cmac import CMAC

JOIN_REQUEST, JOIN_ACCEPT, UNCONFIRMED_DOWN, CONFIRMED_DOWN = 0x00, 0x20, 0x60, 0xA0
UNCONFIRMED_UP = 0x40
# Length of each network request this device may receive, and the answer it gives ("yes, all accepted").
REQUESTS = {0x02: (2, None), 0x03: (4, b"\x03\x07"), 0x04: (1, b"\x04"), 0x05: (4, b"\x05\x07"),
            0x06: (0, b"\x06"), 0x07: (5, b"\x07\x03"), 0x08: (1, b"\x08"), 0x09: (1, b"\x09"),
            0x0A: (4, b"\x0a\x03"), 0x0D: (5, None)}


def aes(key: bytes, data: bytes) -> bytes:
    return Cipher(algorithms.AES(key), modes.ECB()).encryptor().update(data)


def mic(key: bytes, data: bytes) -> bytes:
    c = CMAC(algorithms.AES(key))
    c.update(data)
    return c.finalize()[:4]


@dataclass
class Session:
    addr: bytes  # little-endian, as sent
    net_key: bytes
    app_key: bytes
    up: int = 0
    down: int = -1


@dataclass
class LorawanDevice:
    dev_eui: str
    join_eui: str
    key: bytes
    battery_pct: int | None = 87
    session: Session | None = None
    nonce: bytes = b""
    ack: bool = False
    answers: bytes = field(default=b"")

    def join_request(self) -> bytes:
        self.nonce = os.urandom(2)
        body = (bytes([JOIN_REQUEST]) + bytes.fromhex(self.join_eui)[::-1] + bytes.fromhex(self.dev_eui)[::-1]
                + self.nonce)
        return body + mic(self.key, body)

    def join_accept(self, frame: bytes) -> bool:
        """True when this frame was the answer to this device's own request."""
        if frame[0] != JOIN_ACCEPT or not self.nonce or (len(frame) - 1) % 16:
            return False
        plain = aes(self.key, frame[1:])
        if mic(self.key, frame[:1] + plain[:-4]) != plain[-4:]:
            return False
        seed = plain[:6] + self.nonce + bytes(7)  # AppNonce, NetID, DevNonce, padding
        self.session = Session(plain[6:10], aes(self.key, b"\x01" + seed), aes(self.key, b"\x02" + seed))
        self.nonce, self.ack, self.answers = b"", False, b""
        return True

    def _crypt(self, port: int, data: bytes, down: int, count: int) -> bytes:
        s = self.session
        key = s.app_key if port else s.net_key
        stream = b"".join(aes(key, b"\x01" + bytes(4) + bytes([down]) + s.addr + count.to_bytes(4, "little")
                              + bytes([0, i + 1])) for i in range((len(data) + 15) // 16))
        return bytes(a ^ b for a, b in zip(data, stream, strict=False))

    def _mic(self, body: bytes, down: int, count: int) -> bytes:
        s = self.session
        return mic(s.net_key, b"\x49" + bytes(4) + bytes([down]) + s.addr + count.to_bytes(4, "little")
                   + bytes([0, len(body)]) + body)

    def uplink(self, port: int, data: bytes) -> bytes:
        s = self.session
        options, self.answers = self.answers[:15], b""
        control = (0x20 if self.ack else 0) | len(options)
        body = (bytes([UNCONFIRMED_UP]) + s.addr + bytes([control]) + (s.up & 0xFFFF).to_bytes(2, "little") + options
                + bytes([port]) + self._crypt(port, data, 0, s.up))
        frame = body + self._mic(body, 0, s.up)
        s.up += 1
        self.ack = False
        return frame

    def downlink(self, frame: bytes) -> tuple[int, bytes] | None:
        """(port, data) of a genuine new downlink to this device, otherwise None."""
        s = self.session
        if not s or frame[0] not in (UNCONFIRMED_DOWN, CONFIRMED_DOWN) or frame[1:5] != s.addr:
            return None
        count = int.from_bytes(frame[6:8], "little")
        if self._mic(frame[:-4], 1, count) != frame[-4:] or count <= s.down:
            return None
        s.down = count
        self.ack = frame[0] == CONFIRMED_DOWN
        end = 8 + (frame[5] & 0x0F)
        options, rest = frame[8:end], frame[end:-4]
        port, data = (rest[0], self._crypt(rest[0], rest[1:], 1, count)) if rest else (0, b"")
        self._network_requests(options if port else options + data)
        return (port, data) if port else (0, b"")

    def _network_requests(self, commands: bytes) -> None:
        while commands and commands[0] in REQUESTS:
            code = commands[0]
            length, answer = REQUESTS[code]
            if code == 0x06:  # device status: battery 1..254, or 0 for mains; then link margin
                answer += bytes([max(1, round(self.battery_pct * 2.54)) if self.battery_pct else 0, 10])
            self.answers += answer or b""
            commands = commands[1 + length:]
