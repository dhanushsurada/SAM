import { test } from "node:test";
import assert from "node:assert/strict";
import {
  computeRmsLevel,
  concatInt16Chunks,
  downsampleFloat32ToInt16,
  int16ToBase64,
} from "./liveAudioStream.ts";

test("computeRmsLevel returns 0 for silence and <= 1 for active signals", () => {
  assert.equal(computeRmsLevel(new Float32Array(0)), 0);
  assert.equal(computeRmsLevel(new Float32Array([0, 0, 0, 0])), 0);
  const rms = computeRmsLevel(new Float32Array([0.5, -0.5, 0.5, -0.5]));
  assert.ok(Math.abs(rms - 0.5) < 1e-6);
});

test("downsampleFloat32ToInt16 reduces 48kHz to 16kHz preserving range", () => {
  const input = new Float32Array(480); // 10ms at 48kHz
  input.fill(0.5);
  const out = downsampleFloat32ToInt16(input, 48000, 16000);
  assert.equal(out.length, 160);
  assert.ok(Math.abs(out[0] - Math.round(0.5 * 32767)) <= 2);
});

test("concatInt16Chunks keeps newest samples up to maxSamples cap", () => {
  const a = new Int16Array([1, 2, 3]);
  const b = new Int16Array([4, 5, 6]);
  const joined = concatInt16Chunks([a, b], 4);
  assert.deepEqual(Array.from(joined), [3, 4, 5, 6]);
});

test("int16ToBase64 encodes little-endian PCM16 round-trippable bytes", () => {
  const samples = new Int16Array([256, -1]);
  const b64 = int16ToBase64(samples);
  const decoded = Buffer.from(b64, "base64");
  assert.equal(decoded.readInt16LE(0), 256);
  assert.equal(decoded.readInt16LE(2), -1);
});
