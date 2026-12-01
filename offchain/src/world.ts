// The emulated chain the scenarios run on: two funded wallets, Alice and Bob.
import {
  Emulator,
  Lucid,
  type LucidEvolution,
  type UTxO,
  generateEmulatorAccount,
  getAddressDetails,
} from "@lucid-evolution/lucid";

const STARTING_BALANCE_IN_LOVELACE = 1_000_000_000n;

export type Wallet = {
  seedPhrase: string;
  address: string;
  paymentKeyHash: string;
};

export type World = {
  lucid: LucidEvolution;
  emulator: Emulator;
  alice: Wallet;
  bob: Wallet;
};

export async function createWorld(): Promise<World> {
  const aliceAccount = generateEmulatorAccount({ lovelace: STARTING_BALANCE_IN_LOVELACE });
  const bobAccount = generateEmulatorAccount({ lovelace: STARTING_BALANCE_IN_LOVELACE });
  const emulator = new Emulator([aliceAccount, bobAccount]);
  const lucid = await Lucid(emulator, "Custom");

  const world = {
    lucid,
    emulator,
    alice: walletFromAccount(aliceAccount),
    bob: walletFromAccount(bobAccount),
  };
  useWallet(world, world.alice);
  return world;
}

/** From now on, transactions are balanced and signed by this wallet. */
export function useWallet(world: World, wallet: Wallet): void {
  world.lucid.selectWallet.fromSeed(wallet.seedPhrase);
}

export async function utxosOfCurrentWallet(world: World): Promise<UTxO[]> {
  return world.lucid.wallet().getUtxos();
}

export async function utxosAt(world: World, address: string): Promise<UTxO[]> {
  return world.lucid.utxosAt(address);
}

/** Moves the emulator's clock forward by this many milliseconds. */
export function waitFor(world: World, milliseconds: number): void {
  const slots = Math.ceil(milliseconds / 1000);
  world.emulator.awaitSlot(slots);
}

export function currentTime(world: World): number {
  return world.emulator.now();
}

function walletFromAccount(account: { seedPhrase: string; address: string }): Wallet {
  return {
    seedPhrase: account.seedPhrase,
    address: account.address,
    paymentKeyHash: paymentKeyHashOf(account.address),
  };
}

function paymentKeyHashOf(address: string): string {
  const paymentCredential = getAddressDetails(address).paymentCredential;
  if (paymentCredential === undefined) {
    throw new Error(`address ${address} has no payment credential`);
  }
  return paymentCredential.hash;
}
