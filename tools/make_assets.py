"""번들 리소스 생성 스크립트 (개발용, 한 번만 실행하면 됨).

생성물
    assets/icon.png, assets/icon.ico         앱/트레이 아이콘
    assets/sounds/default_alarm.mp3          기본 알람음 (mp3 미지정 시)
    assets/sounds/fallback_beep.wav          대체 비프음 (mp3 재생 실패 시)

필요 패키지: pip install pillow lameenc
"""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
RATE = 44100


# ---------------------------------------------------------------------------
# 사운드
# ---------------------------------------------------------------------------

def bell(freq: float, duration: float, rate: int = RATE) -> list[float]:
    """부드러운 벨 소리 (배음 + 지수 감쇠)."""
    n = int(duration * rate)
    out = []
    for i in range(n):
        t = i / rate
        attack = min(1.0, t / 0.005)
        env = attack * math.exp(-t * 4.2)
        s = (
            math.sin(2 * math.pi * freq * t)
            + 0.45 * math.sin(2 * math.pi * freq * 2.0 * t) * math.exp(-t * 3)
            + 0.18 * math.sin(2 * math.pi * freq * 3.01 * t) * math.exp(-t * 6)
        )
        out.append(s * env)
    return out


def mix_into(buffer: list[float], samples: list[float], offset: int, gain: float) -> None:
    end = offset + len(samples)
    if end > len(buffer):
        buffer.extend([0.0] * (end - len(buffer)))
    for i, s in enumerate(samples):
        buffer[offset + i] += s * gain


def make_default_alarm() -> list[float]:
    """도-미-솔-도 아르페지오를 두 번 + 짧은 쉼 (약 3.2초, 반복 재생에 자연스럽게 이어짐)."""
    notes = [1046.5, 1318.5, 1568.0, 2093.0]  # C6 E6 G6 C7
    total = int(3.2 * RATE)
    buffer = [0.0] * total
    step = int(0.16 * RATE)
    for rep in range(2):
        base = rep * int(1.2 * RATE)
        for i, f in enumerate(notes):
            mix_into(buffer, bell(f, 0.9), base + i * step, 0.33)
    buffer = buffer[:total]
    peak = max(abs(s) for s in buffer) or 1.0
    return [s / peak * 0.85 for s in buffer]


def make_beep(rate: int = 22050) -> list[float]:
    """삐-삐-삐 (880Hz) + 쉼."""
    out: list[float] = []
    for _ in range(3):
        n = int(0.12 * rate)
        for i in range(n):
            t = i / rate
            edge = min(1.0, i / 200, (n - i) / 200)
            out.append(0.6 * edge * math.sin(2 * math.pi * 880 * t))
        out.extend([0.0] * int(0.08 * rate))
    out.extend([0.0] * int(0.5 * rate))
    return out


def to_pcm16(samples: list[float]) -> bytes:
    return b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32767)) for s in samples)


def write_wav(path: Path, samples: list[float], rate: int) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(to_pcm16(samples))


def write_mp3(path: Path, samples: list[float], rate: int = RATE) -> None:
    import lameenc

    enc = lameenc.Encoder()
    enc.set_bit_rate(128)
    enc.set_in_sample_rate(rate)
    enc.set_channels(1)
    enc.set_quality(2)
    data = enc.encode(to_pcm16(samples)) + enc.flush()
    path.write_bytes(data)


# ---------------------------------------------------------------------------
# 아이콘
# ---------------------------------------------------------------------------

def make_icon(size: int = 1024):
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 1024
    accent = (91, 141, 239, 255)
    accent_dark = (58, 104, 206, 255)
    face = (246, 248, 252, 255)
    ink = (30, 34, 44, 255)

    # 다리
    d.line([(300 * s, 830 * s), (220 * s, 950 * s)], fill=accent_dark, width=int(70 * s))
    d.line([(724 * s, 830 * s), (804 * s, 950 * s)], fill=accent_dark, width=int(70 * s))
    # 벨
    d.ellipse([90 * s, 70 * s, 400 * s, 380 * s], fill=accent_dark)
    d.ellipse([624 * s, 70 * s, 934 * s, 380 * s], fill=accent_dark)
    # 몸체 + 문자판
    d.ellipse([132 * s, 172 * s, 892 * s, 932 * s], fill=accent)
    d.ellipse([222 * s, 262 * s, 802 * s, 842 * s], fill=face)
    cx, cy = 512 * s, 552 * s
    # 눈금
    for i in range(12):
        a = math.radians(i * 30)
        r1, r2 = 250 * s, (215 if i % 3 == 0 else 232) * s
        d.line(
            [(cx + r1 * math.sin(a), cy - r1 * math.cos(a)), (cx + r2 * math.sin(a), cy - r2 * math.cos(a))],
            fill=(150, 158, 172, 255),
            width=int((18 if i % 3 == 0 else 10) * s),
        )
    # 바늘 (7시)
    d.line([(cx, cy), (cx, cy - 190 * s)], fill=ink, width=int(44 * s))
    d.line([(cx, cy), (cx - 115 * s, cy + 70 * s)], fill=ink, width=int(52 * s))
    r = 42 * s
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(239, 91, 91, 255))
    return img


def make_ui_images() -> None:
    """스타일시트용 작은 PNG (체크 표시, 화살표). SVG 플러그인 없이도 exe 에서 보이도록 PNG 사용."""
    from PIL import Image, ImageDraw

    out = ASSETS / "ui"
    out.mkdir(parents=True, exist_ok=True)
    scale = 8

    def canvas(size):
        img = Image.new("RGBA", (size * scale, size * scale), (0, 0, 0, 0))
        return img, ImageDraw.Draw(img)

    def save(img, name, size):
        img.resize((size, size), Image.LANCZOS).save(out / name)
        img.resize((size * 2, size * 2), Image.LANCZOS).save(out / name.replace(".png", "@2x.png"))

    white = (255, 255, 255, 255)
    grey = (170, 178, 192, 255)

    img, d = canvas(16)
    d.line([(3.5 * scale, 8.5 * scale), (6.5 * scale, 11.5 * scale), (12.5 * scale, 4.5 * scale)],
           fill=white, width=int(2.2 * scale), joint="curve")
    save(img, "check.png", 16)

    for name, pts in (
        ("chevron-down.png", [(4, 6), (8, 10), (12, 6)]),
        ("chevron-up.png", [(4, 10), (8, 6), (12, 10)]),
        ("chevron-left.png", [(10, 4), (6, 8), (10, 12)]),
        ("chevron-right.png", [(6, 4), (10, 8), (6, 12)]),
    ):
        img, d = canvas(16)
        d.line([(x * scale, y * scale) for x, y in pts], fill=grey, width=int(1.8 * scale), joint="curve")
        save(img, name, 16)


def main() -> None:
    (ASSETS / "sounds").mkdir(parents=True, exist_ok=True)
    make_ui_images()

    write_mp3(ASSETS / "sounds" / "default_alarm.mp3", make_default_alarm())
    write_wav(ASSETS / "sounds" / "fallback_beep.wav", make_beep(), 22050)

    from PIL import Image

    big = make_icon(1024)
    big.resize((256, 256), Image.LANCZOS).save(ASSETS / "icon.png")
    big.resize((256, 256), Image.LANCZOS).save(
        ASSETS / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    )
    print("assets generated in", ASSETS)


if __name__ == "__main__":
    main()
