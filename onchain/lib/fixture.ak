//// Fixtures: the real arguments a validator is evaluated with, so that
//// scripts/run.py can measure its CPU and memory budget before and after
//// optimisation.
////
//// A `fixture_*` test calls `fixture.emit` with the validator's title and its
//// arguments, in application order (any parameters first, then the
//// ScriptContext). Each argument is traced as `fixture:<title>: <cbor hex>`.

use aiken/cbor
use aiken/primitive/bytearray
use aiken/primitive/string

pub fn emit(validator_title: String, arguments: List<Data>) -> Bool {
  when arguments is {
    [] -> True
    [argument, ..remaining_arguments] -> {
      let label = string.concat(@"fixture:", validator_title)
      trace label: bytearray.to_hex(cbor.serialise(argument))
      emit(validator_title, remaining_arguments)
    }
  }
}
