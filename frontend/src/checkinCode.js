// The code a room's display shows: a time-based one-time code (RFC 6238 with HMAC-SHA256),
// computed from the space's display key and the clock. The server computes the same thing in
// backend/services/common/presence.py; the two must agree digit for digit.

export const CODE_SECONDS = 30;

export function keyFromText(text) {
  const base64 = text.replace(/-/g, '+').replace(/_/g, '/');
  const binary = atob(base64 + '='.repeat((4 - (base64.length % 4)) % 4));
  return Uint8Array.from(binary, (c) => c.charCodeAt(0));
}

export async function codeFor(keyBytes, step) {
  const key = await crypto.subtle.importKey('raw', keyBytes, { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  const counter = new DataView(new ArrayBuffer(8));
  counter.setUint32(0, Math.floor(step / 2 ** 32));
  counter.setUint32(4, step % 2 ** 32);
  const digest = new Uint8Array(await crypto.subtle.sign('HMAC', key, counter.buffer));
  const offset = digest[digest.length - 1] & 0x0f;
  const number =
    (((digest[offset] & 0x7f) << 24) | (digest[offset + 1] << 16) | (digest[offset + 2] << 8) | digest[offset + 3]) >>> 0;
  return String(number % 1000000).padStart(6, '0');
}

export const stepAt = (milliseconds) => Math.floor(milliseconds / 1000 / CODE_SECONDS);
