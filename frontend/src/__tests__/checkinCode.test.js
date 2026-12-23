import { describe, expect, it } from 'vitest';
import { CODE_SECONDS, codeFor, keyFromText, stepAt } from '../checkinCode';

// RFC 6238, appendix B, SHA-256 rows: the 8-digit values there end in these 6 digits.
const RFC_KEY = new TextEncoder().encode('12345678901234567890123456789012');
const RFC_VECTORS = [
  [59, '119246'],
  [1111111109, '084774'],
  [1111111111, '062674'],
  [1234567890, '819424'],
  [2000000000, '698825'],
  [20000000000, '737706'],
];

describe('the code a display shows', () => {
  it.each(RFC_VECTORS)('matches the RFC value at %i seconds', async (seconds, expected) => {
    expect(await codeFor(RFC_KEY, stepAt(seconds * 1000))).toBe(expected);
  });

  it('always has six digits', async () => {
    for (let step = 0; step < 200; step += 1) {
      expect(await codeFor(RFC_KEY, step)).toMatch(/^\d{6}$/);
    }
  });

  it('changes every CODE_SECONDS and not before', () => {
    const start = 1_700_000_010_000;
    expect(stepAt(start + (CODE_SECONDS - 1) * 1000 - 10_000)).toBe(stepAt(start));
    expect(stepAt(start + CODE_SECONDS * 1000)).toBe(stepAt(start) + 1);
  });
});

describe('the display key from the link', () => {
  it('reads URL-safe base64 without padding', () => {
    // 0xfb 0xff 0xfe is "-__-" in URL-safe base64 and "+//+" in the standard alphabet.
    expect(Array.from(keyFromText('-__-'))).toEqual([0xfb, 0xff, 0xfe]);
    expect(Array.from(keyFromText('AQI'))).toEqual([1, 2]);
  });
});
