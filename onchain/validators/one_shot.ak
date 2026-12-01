//// One-shot NFT minting policy, parameterised by a UTxO that must be spent in
//// the minting transaction. Since a UTxO can only be spent once, at most one
//// token can ever be minted under this policy.

use aiken/collection/dict
use aiken/collection/list
use cardano/address
use cardano/assets.{PolicyId}
use cardano/script_context.{Minting, ScriptContext}
use cardano/transaction.{
  Input, Output, OutputReference, Transaction, placeholder,
}
use fixture

pub type Action {
  Mint
  Burn
}

validator one_shot(utxo_ref: OutputReference, token_name: ByteArray) {
  mint(redeemer: Action, policy_id: PolicyId, self: Transaction) {
    expect [Pair(asset_name, quantity)] = self.mint
      |> assets.tokens(policy_id)
      |> dict.to_pairs()
    expect asset_name == token_name
    when redeemer is {
      Mint -> {
        let spends_seed = list.any(
          self.inputs,
          fn(input) { input.output_reference == utxo_ref },
        )
        spends_seed? && (quantity == 1)?
      }
      Burn -> (quantity == -1)?
    }
  }

  else(_) {
    fail
  }
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

const seed =
  OutputReference {
    transaction_id: #"1111111111111111111111111111111111111111111111111111111111111111",
    output_index: 3,
  }

const token_name = "AikenExample"

const policy_id: PolicyId =
  #"22222222222222222222222222222222222222222222222222222222"

fn spending(ref: OutputReference) -> Input {
  Input {
    output_reference: ref,
    output: Output {
      address: address.from_verification_key(
        #"a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c",
      ),
      value: assets.from_lovelace(5_000_000),
      datum: transaction.NoDatum,
      reference_script: None,
    },
  }
}

fn tx(inputs: List<Input>, name: ByteArray, quantity: Int) -> Transaction {
  Transaction {
    ..placeholder,
    inputs,
    mint: assets.from_asset(policy_id, name, quantity),
  }
}

test mint_when_spending_seed() {
  one_shot.mint(
    seed,
    token_name,
    Mint,
    policy_id,
    tx([spending(seed)], token_name, 1),
  )
}

test cannot_mint_without_seed() fail {
  let other = OutputReference { ..seed, output_index: 4 }
  one_shot.mint(
    seed,
    token_name,
    Mint,
    policy_id,
    tx([spending(other)], token_name, 1),
  )
}

test cannot_mint_two() fail {
  one_shot.mint(
    seed,
    token_name,
    Mint,
    policy_id,
    tx([spending(seed)], token_name, 2),
  )
}

test cannot_mint_other_name() fail {
  one_shot.mint(
    seed,
    token_name,
    Mint,
    policy_id,
    tx([spending(seed)], "Other", 1),
  )
}

test burn() {
  one_shot.mint(seed, token_name, Burn, policy_id, tx([], token_name, -1))
}

/// The arguments of a successful mint, for measuring the budget: the policy's
/// two parameters, then the ScriptContext.
test fixture_mint() {
  let p0: Data = seed
  let p1: Data = token_name
  let r: Data = Mint
  let ctx: Data = ScriptContext {
    transaction: tx([spending(seed)], token_name, 1),
    redeemer: r,
    info: Minting(policy_id),
  }
  fixture.emit(@"one_shot.one_shot.mint", [p0, p1, ctx])
}
