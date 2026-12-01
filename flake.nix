{
  description = "Aiken examples: on-chain + off-chain, the Plutus UPLC optimiser and its Agda certifier";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-darwin" ];
    in
    {
      devShells = nixpkgs.lib.genAttrs systems (system:
        let pkgs = nixpkgs.legacyPackages.${system}; in
        {
          default = pkgs.mkShell {
            packages = [ pkgs.python314 pkgs.nodejs_22 ];
            shellHook = ''
              python3 scripts/setup.py && export PATH="$PWD/.tools/bin:$PATH"
            '';
          };
        });
    };
}
