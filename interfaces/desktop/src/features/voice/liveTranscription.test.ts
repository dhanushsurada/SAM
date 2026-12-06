import { test } from "node:test";
import assert from "node:assert/strict";
import { detectWakeWord, formatTranscript, mergeSeedAndLiveTranscript } from "./liveTranscription.ts";

test("detectWakeWord recognizes 'hey sam' and isolates command text", () => {
  const result = detectWakeWord("hey sam what is the weather in San Francisco?");
  assert.equal(result.detected, true);
  assert.equal(result.wakeWordMatched, "hey sam");
  assert.equal(result.commandText, "what is the weather in San Francisco?");
});

test("detectWakeWord handles Whisper comma punctuation between greeting and SAM", () => {
  const result = detectWakeWord("Hey, SAM, open Chrome for me");
  assert.equal(result.detected, true);
  assert.equal(result.wakeWordMatched, "hey sam");
  assert.equal(result.commandText, "open Chrome for me");
});

test("detectWakeWord detects greeting+sam after leading conversational filler", () => {
  const result = detectWakeWord("Um okay, Sam, check my calendar");
  assert.equal(result.detected, true);
  assert.equal(result.wakeWordMatched, "okay sam");
  assert.equal(result.commandText, "check my calendar");
});

test("detectWakeWord recognizes standalone 'sam' with punctuation", () => {
  const result = detectWakeWord("SAM, take a screenshot of my screen");
  assert.equal(result.detected, true);
  assert.equal(result.wakeWordMatched, "sam");
  assert.equal(result.commandText, "take a screenshot of my screen");
});

test("detectWakeWord recognizes solitary wake word without command text yet", () => {
  const result = detectWakeWord("Hey, SAM.");
  assert.equal(result.detected, true);
  assert.equal(result.wakeWordMatched, "hey sam");
  assert.equal(result.commandText, "");
});

test("detectWakeWord ignores non-wake word phrases and similar-sounding words", () => {
  for (const phrase of [
    "good morning everyone how are we doing",
    "open Samsung Notes",
    "I think it's the same thing as yesterday",
  ]) {
    const result = detectWakeWord(phrase);
    assert.equal(result.detected, false, `unexpected wake match for "${phrase}"`);
    assert.equal(result.wakeWordMatched, "");
    assert.equal(result.commandText, "");
  }
});

test("detectWakeWord supports custom configured wake word", () => {
  const result = detectWakeWord("computer, run tests", "computer");
  assert.equal(result.detected, true);
  assert.equal(result.wakeWordMatched, "computer");
  assert.equal(result.commandText, "run tests");
});

test("formatTranscript normalizes spacing and capitalizes first letter", () => {
  assert.equal(formatTranscript("  hello   world  "), "Hello world");
  assert.equal(formatTranscript(""), "");
});

test("mergeSeedAndLiveTranscript avoids duplicating overlapped seed prefix", () => {
  assert.equal(
    mergeSeedAndLiveTranscript("Open chrome", "open chrome and search"),
    "Open chrome and search",
  );
  assert.equal(
    mergeSeedAndLiveTranscript("Open chrome", "search for weather"),
    "Open chrome search for weather",
  );
  assert.equal(mergeSeedAndLiveTranscript("", "check status"), "Check status");
});
