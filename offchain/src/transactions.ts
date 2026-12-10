// Submitting a scenario's transactions and recording what each one cost.
import type { CML, TxSignBuilder } from "@lucid-evolution/lucid";
import { formatAda, logSuccess } from "./output.js";
import type { World } from "./world.js";

const SCRIPT_REJECTION = /failed script execution/i;
const LONGEST_STEP_NAME = 34;
const LONGEST_REJECTION_REASON = 100;

export type TransactionRecord = {
  step: string;
  transactionHash: string;
  fee: bigint;
  sizeInBytes: number;
  memory: bigint;
  cpu: bigint;
};

export type ScenarioTotal = {
  fee: bigint;
  memory: bigint;
  cpu: bigint;
};

type ExecutionUnits = {
  memory: bigint;
  cpu: bigint;
};

export class TransactionLog {
  readonly records: TransactionRecord[] = [];

  constructor(private readonly world: World) {}

  /** Signs with the current wallet, submits, waits for a block and records the costs. */
  async submit(step: string, unsignedTransaction: TxSignBuilder): Promise<void> {
    const signedTransaction = await unsignedTransaction.sign.withWallet().complete();
    const transactionHash = await signedTransaction.submit();
    this.world.emulator.awaitBlock(1);

    const record = recordTransaction(step, transactionHash, signedTransaction.toTransaction());
    this.records.push(record);
    logSuccess(`${step.padEnd(LONGEST_STEP_NAME)} fee=${formatAda(record.fee)}  memory=${record.memory}  cpu=${record.cpu}`);
  }

  /**
   * Checks that the validator rejects this transaction. Any other failure, such
   * as coin selection, is re-thrown, so a negative case can't pass by accident.
   */
  async expectRejectedByScript(step: string, buildTransaction: () => Promise<unknown>): Promise<void> {
    const failure = await failureOf(buildTransaction);
    if (failure === undefined) {
      throw new Error(`expected '${step}' to be rejected, but it succeeded`);
    }
    if (!SCRIPT_REJECTION.test(failure)) {
      throw new Error(`'${step}' failed, but not because the script rejected it: ${failure}`);
    }
    logSuccess(`${step.padEnd(LONGEST_STEP_NAME)} rejected as expected (${firstLineOf(failure)})`);
  }

  total(): ScenarioTotal {
    const total = { fee: 0n, memory: 0n, cpu: 0n };
    for (const record of this.records) {
      total.fee += record.fee;
      total.memory += record.memory;
      total.cpu += record.cpu;
    }
    return total;
  }
}

function recordTransaction(step: string, transactionHash: string, transaction: CML.Transaction): TransactionRecord {
  const executionUnits = executionUnitsOf(transaction);
  return {
    step,
    transactionHash,
    fee: transaction.body().fee(),
    sizeInBytes: transaction.to_cbor_bytes().length,
    memory: executionUnits.memory,
    cpu: executionUnits.cpu,
  };
}

/** The error message the attempt failed with, or undefined if it succeeded. */
async function failureOf(attempt: () => Promise<unknown>): Promise<string | undefined> {
  try {
    await attempt();
    return undefined;
  } catch (error) {
    return error instanceof Error ? error.message : String(error);
  }
}

function firstLineOf(message: string): string {
  return message.split("\n")[0].slice(0, LONGEST_REJECTION_REASON);
}

// --- execution units ---------------------------------------------------------------

/** The sum of the execution units of every redeemer in the transaction. */
function executionUnitsOf(transaction: CML.Transaction): ExecutionUnits {
  const redeemers = transaction.witness_set().redeemers();
  if (redeemers === undefined) {
    return { memory: 0n, cpu: 0n };
  }
  const allExecutionUnits = [
    ...executionUnitsOfLegacyRedeemers(redeemers),
    ...executionUnitsOfMapRedeemers(redeemers),
  ];
  return sumOf(allExecutionUnits);
}

// Redeemers come either as a list (the legacy format) or as a map.
function executionUnitsOfLegacyRedeemers(redeemers: CML.Redeemers): CML.ExUnits[] {
  const legacyRedeemers = redeemers.as_arr_legacy_redeemer();
  if (legacyRedeemers === undefined) {
    return [];
  }
  const executionUnits = [];
  for (let index = 0; index < legacyRedeemers.len(); index++) {
    executionUnits.push(legacyRedeemers.get(index).ex_units());
  }
  return executionUnits;
}

function executionUnitsOfMapRedeemers(redeemers: CML.Redeemers): CML.ExUnits[] {
  const redeemerMap = redeemers.as_map_redeemer_key_to_redeemer_val();
  if (redeemerMap === undefined) {
    return [];
  }
  const keys = redeemerMap.keys();
  const executionUnits = [];
  for (let index = 0; index < keys.len(); index++) {
    executionUnits.push(redeemerMap.get(keys.get(index))!.ex_units());
  }
  return executionUnits;
}

function sumOf(allExecutionUnits: CML.ExUnits[]): ExecutionUnits {
  const sum = { memory: 0n, cpu: 0n };
  for (const executionUnits of allExecutionUnits) {
    sum.memory += executionUnits.mem();
    sum.cpu += executionUnits.steps();
  }
  return sum;
}
