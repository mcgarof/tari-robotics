const DECIMAL = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/;
const FLOAT32_MAX = 2 ** 128 - 2 ** 104;
const FLOAT32_MIN_NORMAL = 2 ** -126;

/** Advisory FLOAT32 input validation shared by tuning and motion profiles. */
export function parseFloat32Draft(text: string): { value: number } | { error: string } {
  const token = text.trim();
  if (!DECIMAL.test(token)) return { error: "Enter a decimal number." };
  const value = Number(token);
  if (!Number.isFinite(value) || Math.abs(value) > FLOAT32_MAX) {
    return { error: "Outside FLOAT32 range." };
  }
  const rounded = Math.fround(value);
  // Also reject non-zero decimal mantissas that underflow even in JavaScript.
  if ((value === 0 && /[1-9]/.test(token.split(/[eE]/)[0])) ||
      (value !== 0 && Math.abs(rounded) < FLOAT32_MIN_NORMAL)) {
    return { error: "Underflow or subnormal FLOAT32 value." };
  }
  return { value };
}
