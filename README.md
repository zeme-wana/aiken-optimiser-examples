# aiken-examples

End-to-end [Aiken](https://aiken-lang.org) smart-contract examples you can run with one command. All validators live in one Aiken project, [`onchain/`](onchain). Each example covers:

- **On-chain**: an Aiken validator plus unit tests (`aiken check`).
- **Off-chain**: a full transaction scenario (lock/unlock, mint/burn, and transactions that must be rejected) built with [Lucid Evolution](https://github.com/Anastasia-Labs/lucid-evolution). It runs against an in-process ledger emulator, so you don't need a node, keys or a faucet.
- **Optimisation**: the Aiken blueprint is put through the Plutus [`uplc`](https://plutus.cardano.intersectmbo.org/docs/uplc-cli-tool) optimiser. Raw and optimised scripts are compared on size, on budget per validator, and on fees over the whole scenario.
- **Certification**: `uplc optimise --certify` writes an Agda certificate for every optimiser pass that has a certifier. Passes without one yet (currently Case-of-Case, Constant Folding and Hoist Polymorphic Builtins) are listed in the report but not certified; set `CERTIFIED_ONLY=1` to skip them. With `--certify-agda`, Agda then type-checks the certificate; without it, the certificate is generated but not checked.

| example | kind | what it shows |
|---|---|---|
| [`hello_world`](onchain/validators/hello_world.ak) | spend | datum + redeemer + required signer |
| [`vesting`](onchain/validators/vesting.ak) | spend | validity intervals (time locks), two spending paths |
| [`one_shot`](onchain/validators/one_shot.ak) | mint | parameterised validator (`applyParamsToScript`), one-shot NFT policy |

## Toolchain

The complete toolchain is:

| tool | version | used for | get it |
|---|---|---|---|
| Aiken | 1.1.24 | compiling and testing the validators | [release](https://github.com/aiken-lang/aiken/releases/tag/v1.1.24) |
| `uplc` | 1.72.0.0 | optimiser, budget evaluation, certifier | [Plutus release](https://github.com/IntersectMBO/plutus/releases/tag/1.72.0.0) (`uplc-<platform>-ghc96`) |
| Node.js + npm | ≥ 20 | off-chain scenarios (Lucid Evolution) | [nodejs.org](https://nodejs.org) |
| Python | ≥ 3.12 (standard library only) | `scripts/setup.py` and `scripts/run.py` | [python.org](https://www.python.org/downloads/) |
| Agda | 2.8.0 | type-checking certificates (optional) | [release](https://github.com/agda/agda/releases/tag/v2.8.0) |
| agda-stdlib | 2.3 | ″ | [release](https://github.com/agda/agda-stdlib/releases/tag/v2.3) |
| plutus-metatheory | 1.72.0.0 | ″ | [Plutus release](https://github.com/IntersectMBO/plutus/releases/tag/1.72.0.0) (`plutus-metatheory.tar.gz`) |

If you install these yourself, put them on `PATH` and list the two Agda libraries in Agda's `libraries` file (`~/.config/agda/libraries`, or `$AGDA_DIR/libraries`). Agda is only needed for `--certify-agda` (see below).

If you prefer, we can set up a local environment for you, in one of two ways. Both install the same pinned, checksum-verified prebuilt binaries into `./.tools`, with nothing installed globally:

```bash
nix develop                  # with Nix: provides Python and Node, then runs scripts/setup.py
python3 scripts/setup.py     # without Nix: needs Python ≥ 3.12 and Node ≥ 20
```

The first run takes a few minutes, because it pre-compiles the part of plutus-metatheory that certificates use. Later runs only check what's installed. Prebuilt binaries exist for `x86_64-linux` and `aarch64-darwin` only. On other platforms, install the toolchain yourself.

Everything lands in `.tools/bin`. `run.py` uses it automatically, and `nix develop` puts it on `PATH`. Without Nix, add it yourself to call the tools directly: `export PATH="$PWD/.tools/bin:$PATH"`. `.tools/bin/agda` is a small wrapper that runs the pinned Agda with the bundled libraries, so it needs no extra configuration.

## Running

```bash
python3 scripts/run.py                          # every example
python3 scripts/run.py vesting                  # one (or more) examples
python3 scripts/run.py --certify-agda vesting   # ...and type-check the certificates with Agda
```

`run.py` builds and tests the `onchain/` project, optimises the blueprint with `uplc`, and generates a certifier report and an Agda certificate per validator. Then, for each example, it runs the off-chain scenario with both the raw and the optimised blueprint and writes the comparison to `out/report.md`.

Useful knobs:

```bash
UPLC_OPT_FLAGS="--opt-cse-which-subterms all" python3 scripts/run.py   # try optimiser settings
CERTIFIED_ONLY=1 python3 scripts/run.py   # only run optimiser passes that have a certifier (--certified-opts-only)
```

## Layout

```
onchain/                  the Aiken project: validators/<example>.ak (validator, tests, fixture)
                          and lib/fixture.ak
offchain/src/examples/    Lucid Evolution scenario per example: <example>.ts
offchain/src/run.ts       runner: tsx src/run.ts <ex> <blueprint.json> [--json out.json]
scripts/setup.py          installs the toolchain into .tools/bin (run by `nix develop`)
scripts/run.py            build, optimise, off-chain, compare, certify
flake.nix                 `nix develop`: Python + Node, then scripts/setup.py
out/                      generated: logs, fixtures, reports, certificates
```

## Adding an example

1. Add `onchain/validators/<name>.ak` with the validator, its unit tests, and a `fixture_*` test.
2. Add `offchain/src/examples/<name>.ts` that exports `run(world, blueprint, reporter)`, and register it in `offchain/src/run.ts`.
3. Run `python3 scripts/run.py --certify-agda <name>`.

## Bumping tools

Versions, URLs and sha256 checksums are pinned at the top of `scripts/setup.py`. Change them there, then re-run `python3 scripts/setup.py` (or `nix develop`).
