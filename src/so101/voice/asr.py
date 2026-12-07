"""Decode the browser's PCM WAV before passing it to the existing ASR."""
import io
import wave

import numpy as np


def transcribe_wav(asr, raw):
    with wave.open(io.BytesIO(raw), 'rb') as wav:
        if wav.getsampwidth() != 2 or wav.getnchannels() != 1 or wav.getnframes() > wav.getframerate() * 15:
            raise ValueError('仅支持 15 秒内单声道 16-bit WAV')
        samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2').astype(np.float32) / 32768
        rate = wav.getframerate()
    return {'text': asr.transcribe(samples, rate), 'engine': asr.describe()}
