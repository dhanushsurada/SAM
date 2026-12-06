/**
 * Live speech recognition & wake word detection utilities.
 * Handles continuous real-time transcription and wake-word parsing ("hey sam" / "sam")
 * so the user gets simultaneous visual feedback and can rectify misheard text.
 */

export interface WakeWordResult {
  detected: boolean;
  wakeWordMatched: string;
  commandText: string;
}

/** Standard wake word aliases for SAM */
export const DEFAULT_WAKE_WORDS: readonly string[] = [
  "hey sam",
  "ok sam",
  "okay sam",
  "hi sam",
  "hello sam",
  "sam",
];

function escapeRegex(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * Checks whether an incoming phrase contains a wake word ("hey sam", "Hey, SAM",
 * leading "SAM", or custom wake word), and extracts any trailing command text.
 */
export function detectWakeWord(
  phrase: string,
  customWakeWord?: string,
): WakeWordResult {
  if (!phrase || !phrase.trim()) {
    return { detected: false, wakeWordMatched: "", commandText: "" };
  }

  const raw = phrase.trim();
  const custom = customWakeWord?.trim().toLowerCase() ?? "";

  if (custom && !DEFAULT_WAKE_WORDS.includes(custom)) {
    const customRe = new RegExp(`(?:^|\\b)${escapeRegex(custom)}(?:\\b|[,!?;:\\s]+)`, "i");
    const m = customRe.exec(raw);
    if (m) {
      const remainder = raw.slice(m.index + m[0].length).replace(/^[ ,.!?;:-]+/, "").trim();
      return {
        detected: true,
        wakeWordMatched: custom,
        commandText: remainder,
      };
    }
  }

  // Greeting + "sam" anywhere in short utterance (handles Whisper's "Hey, Sam, ..." and "He Sam")
  const greetRe = /\b(hey|he|ok|okay|hi|hello)[,\s]+(?:sam|s\.a\.m\.?)\b[,.!?;:\s]*/i;
  const greetMatch = greetRe.exec(raw);
  if (greetMatch) {
    const matched = `${greetMatch[1].toLowerCase()} sam`;
    const remainder = raw
      .slice(greetMatch.index + greetMatch[0].length)
      .replace(/^[ ,.!?;:-]+/, "")
      .trim();
    return {
      detected: true,
      wakeWordMatched: matched,
      commandText: remainder,
    };
  }

  // Standalone "SAM" only at start of utterance (avoids "same"/"Samsung" or mid-sentence false triggers)
  const soloRe = /^\s*(?:sam|s\.a\.m\.?)\b[,.!?;:\s]*/i;
  const soloMatch = soloRe.exec(raw);
  if (soloMatch) {
    const remainder = raw
      .slice(soloMatch[0].length)
      .replace(/^[ ,.!?;:-]+/, "")
      .trim();
    return {
      detected: true,
      wakeWordMatched: "sam",
      commandText: remainder,
    };
  }

  return { detected: false, wakeWordMatched: "", commandText: "" };
}

/**
 * Normalizes live transcribed text: collapses duplicate spaces, trims,
 * and capitalizes the first character for clean presentation.
 */
export function formatTranscript(raw: string): string {
  const trimmed = raw.trim().replace(/\s+/g, " ");
  if (!trimmed) return "";
  return trimmed.charAt(0).toUpperCase() + trimmed.slice(1);
}

/**
 * Combines any command words already spoken in the wake utterance with subsequent
 * live transcription without repeating overlapping prefix words.
 */
export function mergeSeedAndLiveTranscript(seed: string, live: string): string {
  const cleanSeed = seed.trim();
  const cleanLive = live.trim();
  if (!cleanSeed) return formatTranscript(cleanLive);
  if (!cleanLive) return formatTranscript(cleanSeed);
  const seedLower = cleanSeed.toLowerCase();
  const liveLower = cleanLive.toLowerCase();
  if (liveLower.startsWith(seedLower)) return formatTranscript(cleanLive);
  return formatTranscript(`${cleanSeed} ${cleanLive}`);
}
