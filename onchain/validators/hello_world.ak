//// Hello World: funds locked by `owner` can be spent by `owner` only when the
//// redeemer says the magic words.

use aiken/collection/list
use aiken/crypto.{VerificationKeyHash}
use cardano/script_context.{ScriptContext, Spending}
use cardano/transaction.{OutputReference, Transaction, placeholder}
use fixture

pub type Datum {
  owner: VerificationKeyHash,
}

pub type Redeemer {
  msg: ByteArray,
}

validator hello_world {
  spend(
    datum: Option<Datum>,
    redeemer: Redeemer,
    _own_ref: OutputReference,
    self: Transaction,
  ) {
    expect Some(Datum { owner }) = datum
    let must_say_hello = redeemer.msg == "Hello, World!"
    let must_be_signed = list.has(self.extra_signatories, owner)
    must_say_hello? && must_be_signed?
  }

  else(_) {
    fail
  }
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

const owner: VerificationKeyHash =
  #"a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c"

const own_ref =
  OutputReference {
    transaction_id: #"0000000000000000000000000000000000000000000000000000000000000000",
    output_index: 0,
  }

fn signed_by(signers: List<VerificationKeyHash>) -> Transaction {
  Transaction { ..placeholder, extra_signatories: signers }
}

test succeeds_with_hello_and_signature() {
  hello_world.spend(
    Some(Datum { owner }),
    Redeemer { msg: "Hello, World!" },
    own_ref,
    signed_by([owner]),
  )
}

test fails_with_wrong_message() fail {
  hello_world.spend(
    Some(Datum { owner }),
    Redeemer { msg: "Goodbye, World!" },
    own_ref,
    signed_by([owner]),
  )
}

test fails_without_signature() fail {
  hello_world.spend(
    Some(Datum { owner }),
    Redeemer { msg: "Hello, World!" },
    own_ref,
    signed_by([]),
  )
}

/// The ScriptContext of a successful spend, for measuring the budget.
test fixture_spend() {
  let redeemer: Data = Redeemer { msg: "Hello, World!" }
  let datum: Data = Datum { owner }
  let ctx: Data = ScriptContext {
    transaction: signed_by([owner]),
    redeemer,
    info: Spending { output: own_ref, datum: Some(datum) },
  }
  fixture.emit(@"hello_world.hello_world.spend", [ctx])
}
