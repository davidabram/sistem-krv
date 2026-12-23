{
  description = "sistem-krv: a code-mode MCP server in Blood, on the Ibex engine";

  inputs = {
    blood.url = "github:davidabram/blood/90ea075003bdb5ffe64d61f34be7df226a0d3a36";
    nixpkgs.follows = "blood/nixpkgs";
    rust-overlay = {
      url = "github:oxalica/rust-overlay";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    sistem-jedan.url = "github:davidabram/sistem-jedan/148ecc1f5dfb6823c74e459954c7ad4628703704";
  };

  outputs =
    {
      self,
      nixpkgs,
      blood,
      rust-overlay,
      sistem-jedan,
    }:
    let
      systems = [ "x86_64-linux" ];
      forAllSystems =
        f:
        nixpkgs.lib.genAttrs systems (
          system:
          f (
            import nixpkgs {
              inherit system;
              overlays = [ rust-overlay.overlays.default ];
            }
          )
        );
      parts =
        pkgs:
        pkgs.callPackage ./tools/package.nix {
          blood = blood.packages.${pkgs.stdenv.hostPlatform.system}.blood;
          bloodSource = blood;
          rustToolchain = pkgs.rust-bin.fromRustupToolchainFile ./native/rust-toolchain.toml;
          reference = sistem-jedan.packages.${pkgs.stdenv.hostPlatform.system}.default;
        };
    in
    {
      packages = forAllSystems (pkgs: {
        default = (parts pkgs).app;
        native = (parts pkgs).native;
        reference = sistem-jedan.packages.${pkgs.stdenv.hostPlatform.system}.default;
      });

      checks = forAllSystems (pkgs: {
        inherit (parts pkgs) app selftest units;
      });

      apps = forAllSystems (pkgs: {
        diff = {
          type = "app";
          program = pkgs.lib.getExe (parts pkgs).diff;
        };
      });

      devShells = forAllSystems (pkgs: {
        default = (parts pkgs).shell;
      });

      formatter = forAllSystems (pkgs: pkgs.nixfmt);
    };
}
