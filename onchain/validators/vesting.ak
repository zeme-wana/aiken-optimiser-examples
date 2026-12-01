//// Vesting: the owner can reclaim the funds at any time; the beneficiary can
//// claim them once `lock_until` (POSIX ms) has passed.

use aiken/collection/list
use aiken/crypto.{VerificationKeyHash}
use aiken/interval.{Finite}
use cardano/script_context.{ScriptContext, Spending}
use cardano/transaction.{
  OutputReference, Transaction, ValidityRange, placeholder,
}
use fixture

pub type VestingDatum {
  /// POSIX time in milliseconds.
  lock_until: Int,
  owner: VerificationKeyHash,
  beneficiary: VerificationKeyHash,
}

validator vesting {
  spend(
    datum: Option<VestingDatum>,
    _redeemer: Data,
    _own_ref: OutputReference,
    self: Transaction,
  ) {
    expect Some(VestingDatum { lock_until, owner, beneficiary }) = datum
    or {
      list.has(self.extra_signatories, owner)?,
      and {
        list.has(self.extra_signatories, beneficiary)?,
        valid_after(self.validity_range, lock_until)?,
      },
    }
  }

  else(_) {
    fail
  }
}

fn valid_after(range: ValidityRange, lock_until: Int) -> Bool {
  when range.lower_bound.bound_type is {
    Finite(earliest) -> lock_until <= earliest
    _ -> False
  }
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

const owner: VerificationKeyHash =
  #"a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c"

const beneficiary: VerificationKeyHash =
  #"0a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5"

const lock_until = 1_700_000_000_000

const datum = VestingDatum { lock_until, owner, beneficiary }

const own_ref =
  OutputReference {
    transaction_id: #"0000000000000000000000000000000000000000000000000000000000000000",
    output_index: 0,
  }

fn tx(signers: List<VerificationKeyHash>, valid_from: Int) -> Transaction {
  Transaction {
    ..placeholder,
    extra_signatories: signers,
    validity_range: interval.after(valid_from),
  }
}

test owner_can_always_reclaim() {
  vesting.spend(Some(datum), Void, own_ref, tx([owner], 0))
}

test beneficiary_can_claim_after_deadline() {
  vesting.spend(Some(datum), Void, own_ref, tx([beneficiary], lock_until + 1))
}

test beneficiary_cannot_claim_before_deadline() fail {
  vesting.spend(Some(datum), Void, own_ref, tx([beneficiary], lock_until - 1))
}

test stranger_cannot_claim() fail {
  vesting.spend(
    Some(datum),
    Void,
    own_ref,
    tx(
      [#"ffffffffffffffffffffffffffffffffffffffffffffffffffffffff"],
      lock_until,
    ),
  )
}

/// The ScriptContext of the beneficiary path (the most expensive one), for
/// measuring the budget.
test fixture_spend() {
  let d: Data = datum
  let ctx: Data = ScriptContext {
    transaction: tx([beneficiary], lock_until + 1),
    redeemer: Void,
    info: Spending { output: own_ref, datum: Some(d) },
  }
  fixture.emit(@"vesting.vesting.spend", [ctx])
}
