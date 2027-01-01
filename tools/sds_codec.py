#!/usr/bin/env python3
"""Sony 24 kHz mono 32-byte SDS ADPCM codec for the A6500 avsystemsound beep files.

The A6500 (ILCE-6500) /usr/share/avsystemsound/*.bin files are raw Sony SDS ADPCM:
  - 24 kHz, mono
  - 32-byte frames: 1 header byte + 31 signed 8-bit residuals
  - header = (mode << 4) | shift
      mode 0: prediction = 0
      mode 1: prediction = previous_sample * 15 / 16 (integer truncation)
      shift 0..8: step = 1 << shift
      reconstructed = clamp(prediction + (residual << shift), -32768, 32767)

This tool decodes an existing .bin to WAV and encodes 24 kHz mono 16-bit WAV
(or other formats if ffmpeg is installed) into a .bin with a chosen frame count.
"""

import argparse
import math
import shutil
import struct
import subprocess
import tempfile
import wave
from pathlib import Path

SAMPLE_RATE = 24000
SAMPLES_PER_FRAME = 31
FRAME_BYTES = 32

# default slot frame counts taken from the stock A6500 v1.06 files
SLOTS = {
    "ka": ("Dslr_Emnt_Shutter_Ka.bin", 20),
    "sha": ("Dslr_Emnt_Shutter_Sha.bin", 54),
    "kasha": ("Dslr_Emnt_10FPS_Kasha.bin", 74),
}


def decode_sds(raw: bytes):
    """Decode Sony 32-byte SDS ADPCM bytes into list of int16 samples."""
    if not raw or len(raw) % FRAME_BYTES:
        raise ValueError(f"invalid SDS length {len(raw)} (must be a positive multiple of 32)")
    out = []
    prev = 0
    for off in range(0, len(raw), FRAME_BYTES):
        hdr = raw[off]
        mode = (hdr >> 4) & 0x0F
        shift = hdr & 0x0F
        if mode not in (0, 1) or shift > 8:
            raise ValueError(f"invalid SDS frame header 0x{hdr:02x} at frame {off // FRAME_BYTES}")
        for j in range(1, FRAME_BYTES):
            v = struct.unpack_from("<b", raw, off + j)[0]
            pred = 0 if mode == 0 else int((prev * 15) / 16)
            rec = pred + (v << shift)
            if rec > 32767:
                rec = 32767
            elif rec < -32768:
                rec = -32768
            out.append(rec)
            prev = rec
    return out


def read_wav_24k_mono_s16(path: Path):
    """Read a 24 kHz mono 16-bit WAV (also accepts WAVE_FORMAT_EXTENSIBLE)."""
    raw = path.read_bytes()
    if len(raw) < 44 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError("not a RIFF WAVE file")
    pos = 12
    fmt = None
    while pos + 8 <= len(raw):
        cid = raw[pos:pos + 4]
        size = struct.unpack_from("<I", raw, pos + 4)[0]
        body = raw[pos + 8:pos + 8 + size]
        if cid == b"fmt " and len(body) >= 16:
            fmt = struct.unpack_from("<HHIIHH", body, 0)
            if fmt[0] == 0xFFFE and len(body) >= 40:
                fmt = (struct.unpack_from("<H", body, 24)[0],) + fmt[1:]
        elif cid == b"data":
            tag, ch, rate, _, _, bits = fmt
            if (tag, ch, rate, bits) != (1, 1, SAMPLE_RATE, 16):
                raise ValueError(
                    f"WAV must be 24 kHz mono 16-bit PCM (got tag={tag} ch={ch} rate={rate} bits={bits})"
                )
            return list(struct.unpack_from(f"<{len(body) // 2}h", body[: len(body) // 2 * 2], 0))
        pos += 8 + size + (size & 1)
    raise ValueError("WAV missing data chunk")


def decode_any_audio(path: Path):
    """Return 24 kHz mono s16 samples from a WAV or (if ffmpeg exists) MP3/M4A/anything."""
    if path.suffix.lower() == ".wav":
        try:
            return read_wav_24k_mono_s16(path)
        except ValueError:
            pass
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("non-24kHz-mono-WAV input needs ffmpeg on PATH (or convert to 24 kHz mono 16-bit WAV first)")
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        tmp = Path(tf.name)
    try:
        subprocess.check_call(
            [ffmpeg, "-y", "-i", str(path), "-ac", "1", "-ar", str(SAMPLE_RATE), "-sample_fmt", "s16", str(tmp)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return read_wav_24k_mono_s16(tmp)
    finally:
        tmp.unlink(missing_ok=True)


def write_wav(path: Path, samples):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(b"".join(struct.pack("<h", max(-32768, min(32767, s))) for s in samples))


def encode_samples(
    samples,
    total_frames=None,
    trim_lead=True,
    tail_fade_ms=10,
    truncate=False,
    pad_to=None,
):
    """Encode samples into Sony SDS ADPCM.

    total_frames=None means "auto": just enough 31-sample frames for the active
    audio (rounded up), min 1 frame.
    """
    work = list(samples)
    if trim_lead:
        for i, s in enumerate(work):
            if abs(s) > 150:
                work = work[max(0, i - int(0.005 * SAMPLE_RATE)):]
                break
    peak = max((abs(s) for s in work), default=0)
    if peak > 0:
        gain = 29000.0 / peak
        work = [max(-32767, min(32767, int(round(s * gain)))) for s in work]

    end_idx = len(work)
    for i in range(len(work) - 1, -1, -1):
        if abs(work[i]) > 80:
            end_idx = min(len(work), i + int(0.025 * SAMPLE_RATE))
            break
    active = work[:end_idx]

    if total_frames is None:
        total_frames = max(1, math.ceil(len(active) / SAMPLES_PER_FRAME))
    total_samples = total_frames * SAMPLES_PER_FRAME
    if len(active) > total_samples:
        if not truncate:
            raise ValueError(
                f"audio too long: {len(active)} active samples ({len(active) / SAMPLE_RATE:.3f}s), "
                f"slot holds {total_samples} ({total_frames} frames, {total_samples / SAMPLE_RATE:.3f}s). "
                "Pick more --frames or pass --truncate."
            )
        active = active[:total_samples]

    fade_len = int(tail_fade_ms / 1000.0 * SAMPLE_RATE)
    for i in range(min(fade_len, len(active))):
        idx = len(active) - min(fade_len, len(active)) + i
        active[idx] = int(round(active[idx] * (1.0 - (i + 1) / min(fade_len, len(active)))))

    padded = active + [0] * (total_samples - len(active))
    out = bytearray()
    prev = 0
    sq_err = 0.0
    sig_sq = 0.0
    for f in range(total_frames):
        chunk = padded[f * SAMPLES_PER_FRAME:(f + 1) * SAMPLES_PER_FRAME]
        if all(x == 0 for x in chunk) and prev == 0:
            out.append(0x00)
            out.extend(b"\x00" * SAMPLES_PER_FRAME)
            continue
        best = None
        for mode in (0, 1):
            for sh in range(9):
                p = prev
                err = 0
                fb = bytearray([(mode << 4) | sh])
                fdec = []
                for target in chunk:
                    pred = 0 if mode == 0 else int((p * 15) / 16)
                    diff = target - pred
                    step = 1 << sh
                    q = max(-128, min(127, int(round(diff / float(step)))))
                    rec = max(-32768, min(32767, pred + (q << sh)))
                    d = target - rec
                    err += d * d
                    fb.append(q & 0xFF)
                    fdec.append(rec)
                    p = rec
                if best is None or err < best[0]:
                    best = (err, fb, fdec, p)
        out.extend(best[1])
        prev = best[3]
        for t, r in zip(chunk, best[2]):
            sq_err += (t - r) ** 2
            sig_sq += t * t
    snr = 10.0 * math.log10(sig_sq / max(1e-9, sq_err))
    return bytes(out), {
        "frames": total_frames,
        "bytes": len(out),
        "active_samples": len(active),
        "active_sec": len(active) / SAMPLE_RATE,
        "snr_db": snr,
    }


def inspect(raw: bytes):
    samples = decode_sds(raw)
    frames = len(raw) // FRAME_BYTES
    peak = max((abs(s) for s in samples), default=0)
    active = 0
    for i, s in enumerate(samples):
        if abs(s) > 120:
            active = i + 1
    rms = math.sqrt(sum(s * s for s in samples) / max(1, len(samples)))
    return {
        "bytes": len(raw),
        "frames": frames,
        "seconds": frames * SAMPLES_PER_FRAME / SAMPLE_RATE,
        "peak": peak,
        "rms": rms,
        "active_seconds": active / SAMPLE_RATE,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", type=Path)
    ap.add_argument("-o", "--out", type=Path, default=None)
    ap.add_argument("--slot", choices=sorted(SLOTS), default=None,
                    help="ka/sha/kasha: use that slot's stock frame count and output name")
    ap.add_argument("--frames", type=int, default=None,
                    help="explicit frame count (1 frame = 31 samples = 32 bytes = 1.292 ms)")
    ap.add_argument("--decode", action="store_true", help="decode a .bin to WAV")
    ap.add_argument("--inspect", action="store_true", help="print info about a .bin")
    ap.add_argument("--no-trim-lead", action="store_true")
    ap.add_argument("--tail-fade-ms", type=int, default=10)
    ap.add_argument("--truncate", action="store_true")
    args = ap.parse_args()

    if args.decode or args.inspect:
        raw = args.input.read_bytes()
        info = inspect(raw)
        if args.inspect:
            print(" ".join(f"{k}={v:.4f}" if isinstance(v, float) else f"{k}={v}" for k, v in info.items()))
        if args.decode:
            out = args.out or args.input.with_suffix(".wav")
            write_wav(out, decode_sds(raw))
            print(f"decoded {args.input} -> {out} ({info['seconds']:.3f}s)")
        return

    frames = args.frames
    if args.slot:
        name, stock_frames = SLOTS[args.slot]
        if frames is None:
            frames = stock_frames
        if args.out is None:
            args.out = Path(name)
    if args.out is None:
        args.out = Path(args.input.stem + ".bin")

    samples = decode_any_audio(args.input)
    raw, enc = encode_samples(
        samples,
        total_frames=frames,
        trim_lead=not args.no_trim_lead,
        tail_fade_ms=args.tail_fade_ms,
        truncate=args.truncate,
    )
    # self check
    info = inspect(raw)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(raw)
    print(
        f"OK {args.out} bytes={info['bytes']} frames={info['frames']} "
        f"dur={info['seconds']:.3f}s active={info['active_seconds']:.3f}s "
        f"snr={enc['snr_db']:.2f}dB"
    )


if __name__ == "__main__":
    main()
