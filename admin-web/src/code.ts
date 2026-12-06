export const CODE_DIGITS = 12;

/** Formats free input as the enrollment code mask `NNNN-NNNN-NNNN`, dropping non-digits. */
export function formatCode(input: string): string {
  const digits = input.replace(/\D/g, "").slice(0, CODE_DIGITS);
  return digits.match(/.{1,4}/g)?.join("-") ?? "";
}

export function isCompleteCode(code: string): boolean {
  return /^\d{4}-\d{4}-\d{4}$/.test(code);
}
