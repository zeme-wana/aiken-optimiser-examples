// Reading validators from an Aiken blueprint (CIP-57 plutus.json).
import { readFileSync } from "node:fs";
import type { Script } from "@lucid-evolution/lucid";

export type Blueprint = {
  preamble: { title: string; plutusVersion: string };
  validators: BlueprintValidator[];
};

type BlueprintValidator = {
  title: string;
  compiledCode: string;
  hash: string;
};

export function loadBlueprint(path: string): Blueprint {
  return JSON.parse(readFileSync(path, "utf8"));
}

/** The validator's compiled code, by its full title, e.g. "hello_world.hello_world.spend". */
export function findCompiledCode(blueprint: Blueprint, validatorTitle: string): string {
  const validator = blueprint.validators.find((candidate) => candidate.title === validatorTitle);
  if (validator === undefined) {
    const knownTitles = blueprint.validators.map((candidate) => candidate.title).join(", ");
    throw new Error(`validator '${validatorTitle}' is not in the blueprint (it has: ${knownTitles})`);
  }
  return validator.compiledCode;
}

/** The validator as a Plutus V3 script, by its full title. */
export function findValidatorScript(blueprint: Blueprint, validatorTitle: string): Script {
  return plutusV3Script(findCompiledCode(blueprint, validatorTitle));
}

export function plutusV3Script(compiledCode: string): Script {
  return { type: "PlutusV3", script: compiledCode };
}
