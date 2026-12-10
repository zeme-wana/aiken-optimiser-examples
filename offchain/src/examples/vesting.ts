// Off-chain scenario for onchain/validators/vesting.ak: the owner can always
// take the funds back; the beneficiary can claim them after a deadline.
import { Constr, Data, type Script, type UTxO, validatorToAddress } from "@lucid-evolution/lucid";
import { type Blueprint, findValidatorScript } from "../blueprint.js";
import type { TransactionLog } from "../transactions.js";
import { type Wallet, type World, currentTime, useWallet, utxosAt, waitFor } from "../world.js";

const VALIDATOR_TITLE = "vesting.vesting.spend";
const VESTED_LOVELACE = 20_000_000n;
const ONE_HOUR = 60 * 60 * 1000;
const ONE_MINUTE = 60 * 1000;

type Contract = {
  script: Script;
  address: string;
};

type Vesting = {
  lockUntil: bigint;
  owner: Wallet;
  beneficiary: Wallet;
};

export async function runScenario(world: World, blueprint: Blueprint, transactions: TransactionLog): Promise<void> {
  const contract = loadContract(blueprint);
  const { alice, bob } = world;
  const vesting = { lockUntil: BigInt(currentTime(world) + ONE_HOUR), owner: alice, beneficiary: bob };

  useWallet(world, alice);
  await transactions.submit("vest 20 ADA (a)", await vestFunds(world, contract, vesting));
  await transactions.submit("vest 20 ADA (b)", await vestFunds(world, contract, vesting));
  const [firstVestedFunds, secondVestedFunds] = await utxosAt(world, contract.address);

  useWallet(world, bob);
  await transactions.expectRejectedByScript("beneficiary claims too early", () =>
    claimFunds(world, contract, firstVestedFunds, bob),
  );

  useWallet(world, alice);
  await transactions.submit("owner reclaims (a)", await reclaimFunds(world, contract, firstVestedFunds, alice));

  waitFor(world, ONE_HOUR + ONE_MINUTE);
  useWallet(world, bob);
  await transactions.expectRejectedByScript("claim after deadline, unsigned", () =>
    claimFundsWithoutSignature(world, contract, secondVestedFunds),
  );
  await transactions.submit(
    "beneficiary claims after deadline",
    await claimFunds(world, contract, secondVestedFunds, bob),
  );
}

function loadContract(blueprint: Blueprint): Contract {
  const script = findValidatorScript(blueprint, VALIDATOR_TITLE);
  return { script, address: validatorToAddress("Custom", script) };
}

// --- transactions ---------------------------------------------------------------

function vestFunds(world: World, contract: Contract, vesting: Vesting) {
  return world.lucid
    .newTx()
    .pay.ToContract(contract.address, { kind: "inline", value: datum(vesting) }, { lovelace: VESTED_LOVELACE })
    .complete();
}

/** The owner can take the funds back at any time, so no validity interval is needed. */
function reclaimFunds(world: World, contract: Contract, vestedFunds: UTxO, owner: Wallet) {
  return world.lucid
    .newTx()
    .collectFrom([vestedFunds], REDEEMER)
    .attach.SpendingValidator(contract.script)
    .addSigner(owner.address)
    .complete();
}

/** The beneficiary's claim is valid from now on: the validator compares that with the deadline. */
function claimFunds(world: World, contract: Contract, vestedFunds: UTxO, beneficiary: Wallet) {
  return world.lucid
    .newTx()
    .collectFrom([vestedFunds], REDEEMER)
    .attach.SpendingValidator(contract.script)
    .addSigner(beneficiary.address)
    .validFrom(currentTime(world))
    .complete();
}

function claimFundsWithoutSignature(world: World, contract: Contract, vestedFunds: UTxO) {
  return world.lucid
    .newTx()
    .collectFrom([vestedFunds], REDEEMER)
    .attach.SpendingValidator(contract.script)
    .validFrom(currentTime(world))
    .complete();
}

// --- on-chain data: mirrors `VestingDatum { lock_until, owner, beneficiary }` --

const REDEEMER = Data.void();

function datum(vesting: Vesting): string {
  return Data.to(new Constr(0, [vesting.lockUntil, vesting.owner.paymentKeyHash, vesting.beneficiary.paymentKeyHash]));
}
