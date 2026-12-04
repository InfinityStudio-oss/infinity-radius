/**
 * SMS segment counting, mirroring segments() in
 * apps/api/app/services/sms_templates.py. Display only — the server's
 * count is what is logged and billed.
 */

const GSM7 = new Set(
  "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZ" +
    "ÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà",
);
const GSM7_EXT = new Set("^{}\[~]|€");

export function smsSegments(body: string): number {
  if (body.length === 0) return 0;
  const chars = Array.from(body);
  if (chars.every((ch) => GSM7.has(ch) || GSM7_EXT.has(ch))) {
    const length = chars.reduce((n, ch) => n + (GSM7_EXT.has(ch) ? 2 : 1), 0);
    return length <= 160 ? 1 : Math.ceil(length / 153);
  }
  // UCS-2 counts UTF-16 code units: JS string length is exactly that.
  return body.length <= 70 ? 1 : Math.ceil(body.length / 67);
}
