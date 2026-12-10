// Terminal output, in the same style as scripts/run.py.
// Everything goes to stderr, so stdout stays free for other uses.

const GREEN = "32";
const LOVELACE_PER_ADA = 1_000_000;

export function log(message: string): void {
  process.stderr.write(message + "\n");
}

export function logScenario(example: string, blueprintPath: string): void {
  log(`▶ ${example} (${blueprintPath})`);
}

export function logSuccess(message: string): void {
  log(`${coloured("✔", GREEN)} ${message}`);
}

export function formatAda(lovelace: bigint): string {
  const ada = Number(lovelace) / LOVELACE_PER_ADA;
  return `${ada.toFixed(6)} ADA`;
}

/** Colours the text only on a terminal, and never when NO_COLOR is set. */
function coloured(text: string, colourCode: string): string {
  if (!useColours()) {
    return text;
  }
  return `\x1b[${colourCode}m${text}\x1b[0m`;
}

function useColours(): boolean {
  if (process.env.NO_COLOR || process.env.TERM === "dumb") {
    return false;
  }
  return process.stderr.isTTY === true;
}
