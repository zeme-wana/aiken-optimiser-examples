// Off-chain scenario for onchain/validators/hello_world.ak: funds locked for an
// owner can only be unlocked by that owner, with the message "Hello, World!".
import { Constr, Data, type Script, type UTxO, fromText, validatorToAddress } from "@lucid-evolution/lucid";
import { type Blueprint, findValidatorScript } from "../blueprint.js";
import type { TransactionLog } from "../transactions.js";
import { type Wallet, type World, useWallet, utxosAt } from "../world.js";

const VALIDATOR_TITLE = "hello_world.hello_world.spend";
const LOCKED_LOVELACE = 10_000_000n;
const RIGHT_MESSAGE = "Hello, World!";
const WRONG_MESSAGE = "Goodbye, World!";

type Contract = {
  script: Script;
  address: string;
};

export async function runScenario(world: World, blueprint: Blueprint, transactions: TransactionLog): Promise<void> {
  const contract = loadContract(blueprint);
  const { alice, bob } = world;

  useWallet(world, alice);
  await transactions.submit("lock 10 ADA", await lockFunds(world, contract, alice));
  const [lockedFunds] = await utxosAt(world, contract.address);

  await transactions.expectRejectedByScript("unlock with wrong message", () =>
    unlockFunds(world, contract, lockedFunds, WRONG_MESSAGE, alice),
  );

  useWallet(world, bob);
  await transactions.expectRejectedByScript("unlock signed by non-owner", () =>
    unlockFunds(world, contract, lockedFunds, RIGHT_MESSAGE, bob),
  );

  useWallet(world, alice);
  await transactions.expectRejectedByScript("unlock without owner signature", () =>
    unlockFundsWithoutSignature(world, contract, lockedFunds, RIGHT_MESSAGE),
  );

  await transactions.submit(
    "unlock with 'Hello, World!'",
    await unlockFunds(world, contract, lockedFunds, RIGHT_MESSAGE, alice),
  );
}

function loadContract(blueprint: Blueprint): Contract {
  const script = findValidatorScript(blueprint, VALIDATOR_TITLE);
  return { script, address: validatorToAddress("Custom", script) };
}

// --- transactions ---------------------------------------------------------------

function lockFunds(world: World, contract: Contract, owner: Wallet) {
  return world.lucid
    .newTx()
    .pay.ToContract(contract.address, { kind: "inline", value: datum(owner) }, { lovelace: LOCKED_LOVELACE })
    .complete();
}

function unlockFunds(world: World, contract: Contract, lockedFunds: UTxO, message: string, signer: Wallet) {
  return world.lucid
    .newTx()
    .collectFrom([lockedFunds], redeemer(message))
    .attach.SpendingValidator(contract.script)
    .addSigner(signer.address)
    .complete();
}

function unlockFundsWithoutSignature(world: World, contract: Contract, lockedFunds: UTxO, message: string) {
  return world.lucid
    .newTx()
    .collectFrom([lockedFunds], redeemer(message))
    .attach.SpendingValidator(contract.script)
    .complete();
}

// --- on-chain data: mirrors `Datum { owner }` and `Redeemer { msg }` ----------

function datum(owner: Wallet): string {
  return Data.to(new Constr(0, [owner.paymentKeyHash]));
}

function redeemer(message: string): string {
  return Data.to(new Constr(0, [fromText(message)]));
}
