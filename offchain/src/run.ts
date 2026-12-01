// Usage: tsx src/run.ts <example> <blueprint.json> [--json <result.json>]
//
// Runs one example's off-chain scenario (lock and unlock, mint and burn, and
// the transactions the validator must reject) in an in-process Cardano
// emulator. The emulator evaluates the real UPLC from the given blueprint, so
// running the same scenario with the raw and the optimised blueprint compares
// their fees and execution units.
import { writeFileSync } from "node:fs";
import { type Blueprint, loadBlueprint } from "./blueprint.js";
import * as helloWorld from "./examples/hello_world.js";
import * as oneShot from "./examples/one_shot.js";
import * as vesting from "./examples/vesting.js";
import { formatAda, log, logScenario } from "./output.js";
import { type ScenarioTotal, TransactionLog } from "./transactions.js";
import { type World, createWorld } from "./world.js";

type Scenario = (world: World, blueprint: Blueprint, transactions: TransactionLog) => Promise<void>;

const SCENARIOS_BY_EXAMPLE: Record<string, Scenario> = {
  hello_world: helloWorld.runScenario,
  one_shot: oneShot.runScenario,
  vesting: vesting.runScenario,
};

type Options = {
  example: string;
  blueprintPath: string;
  resultPath: string | undefined;
};

async function main(): Promise<void> {
  const options = parseArguments(process.argv.slice(2));
  const blueprint = loadBlueprint(options.blueprintPath);
  const world = await createWorld();
  const transactions = new TransactionLog(world);

  logScenario(options.example, options.blueprintPath);
  await SCENARIOS_BY_EXAMPLE[options.example](world, blueprint, transactions);

  const total = transactions.total();
  logTotal(total);
  if (options.resultPath !== undefined) {
    writeResult(options, transactions, total);
  }
}

// --- command line -------------------------------------------------------------

function parseArguments(argumentList: string[]): Options {
  const [example, blueprintPath, ...flags] = argumentList;
  if (example === undefined || blueprintPath === undefined || !isKnownExample(example)) {
    exitWithUsage();
  }
  return { example, blueprintPath, resultPath: parseResultPath(flags) };
}

function isKnownExample(example: string): boolean {
  return Object.hasOwn(SCENARIOS_BY_EXAMPLE, example);
}

function parseResultPath(flags: string[]): string | undefined {
  const jsonFlagIndex = flags.indexOf("--json");
  if (jsonFlagIndex === -1) {
    return undefined;
  }
  const resultPath = flags[jsonFlagIndex + 1];
  if (resultPath === undefined) {
    exitWithUsage();
  }
  return resultPath;
}

function exitWithUsage(): never {
  const exampleNames = Object.keys(SCENARIOS_BY_EXAMPLE).join("|");
  log(`usage: tsx src/run.ts <${exampleNames}> <plutus.json> [--json <result.json>]`);
  process.exit(2);
}

// --- results ----------------------------------------------------------------------

function logTotal(total: ScenarioTotal): void {
  log(`Σ fees=${formatAda(total.fee)}  memory=${total.memory}  cpu=${total.cpu}`);
}

function writeResult(options: Options, transactions: TransactionLog, total: ScenarioTotal): void {
  const result = {
    example: options.example,
    blueprint: options.blueprintPath,
    transactions: transactions.records,
    total,
  };
  writeFileSync(options.resultPath!, JSON.stringify(result, writeBigIntAsString, 2));
}

// JSON has no bigint, so amounts are written as decimal strings.
function writeBigIntAsString(_key: string, value: unknown): unknown {
  if (typeof value === "bigint") {
    return value.toString();
  }
  return value;
}

await main();
