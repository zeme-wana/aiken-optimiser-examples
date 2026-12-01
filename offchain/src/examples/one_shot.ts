// Off-chain scenario for onchain/validators/one_shot.ak: a minting policy that
// mints exactly one token, once, because minting must spend a "seed" UTxO.
import {
  Constr,
  Data,
  type Script,
  type UTxO,
  applyParamsToScript,
  fromText,
  mintingPolicyToId,
  toUnit,
} from "@lucid-evolution/lucid";
import { type Blueprint, findCompiledCode, plutusV3Script } from "../blueprint.js";
import type { TransactionLog } from "../transactions.js";
import { type World, useWallet, utxosOfCurrentWallet } from "../world.js";

const VALIDATOR_TITLE = "one_shot.one_shot.mint";
const TOKEN_NAME = fromText("AikenExample");

type Policy = {
  script: Script;
  unit: string;
};

export async function runScenario(world: World, blueprint: Blueprint, transactions: TransactionLog): Promise<void> {
  useWallet(world, world.alice);
  const [seed] = await utxosOfCurrentWallet(world);
  const policy = loadPolicy(blueprint, seed);

  await transactions.expectRejectedByScript("mint 2 tokens (spends seed)", () =>
    mintSpendingSeed(world, policy, seed, 2n),
  );
  await transactions.submit("mint 1 NFT (spends seed)", await mintSpendingSeed(world, policy, seed, 1n));
  await transactions.expectRejectedByScript("mint again", () => mintWithoutSeed(world, policy, 1n));
  await transactions.submit("burn the NFT", await burnOne(world, policy));
}

/** The policy is parameterised by the seed UTxO and the token name. */
function loadPolicy(blueprint: Blueprint, seed: UTxO): Policy {
  const compiledCode = findCompiledCode(blueprint, VALIDATOR_TITLE);
  const script = plutusV3Script(applyParamsToScript(compiledCode, [outputReference(seed), TOKEN_NAME]));
  return { script, unit: toUnit(mintingPolicyToId(script), TOKEN_NAME) };
}

// --- transactions ---------------------------------------------------------------

function mintSpendingSeed(world: World, policy: Policy, seed: UTxO, quantity: bigint) {
  return world.lucid
    .newTx()
    .collectFrom([seed])
    .mintAssets({ [policy.unit]: quantity }, MINT)
    .attach.MintingPolicy(policy.script)
    .complete();
}

function mintWithoutSeed(world: World, policy: Policy, quantity: bigint) {
  return world.lucid
    .newTx()
    .mintAssets({ [policy.unit]: quantity }, MINT)
    .attach.MintingPolicy(policy.script)
    .complete();
}

function burnOne(world: World, policy: Policy) {
  return world.lucid
    .newTx()
    .mintAssets({ [policy.unit]: -1n }, BURN)
    .attach.MintingPolicy(policy.script)
    .complete();
}

// --- on-chain data: mirrors `Action { Mint | Burn }` and `OutputReference` ----

const MINT = Data.to(new Constr(0, []));
const BURN = Data.to(new Constr(1, []));

function outputReference(utxo: UTxO): Constr<string | bigint> {
  return new Constr(0, [utxo.txHash, BigInt(utxo.outputIndex)]);
}
