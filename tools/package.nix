{
  lib,
  stdenvNoCC,
  makeRustPlatform,
  mkShell,
  runCommand,
  removeReferencesTo,
  writeShellScriptBin,
  python3,
  openssl,
  blood,
  bloodSource,
  rustToolchain,
  reference,
}:
let
  root = ../.;
  source =
    paths:
    lib.fileset.toSource {
      inherit root;
      fileset = lib.fileset.unions paths;
    };

  native =
    (makeRustPlatform {
      rustc = rustToolchain;
      cargo = rustToolchain;
    }).buildRustPackage
      {
        pname = "sistem-native";
        version = "0.1.0";
        src = source [
          ../native/Cargo.toml
          ../native/Cargo.lock
          ../native/src
        ];
        sourceRoot = "source/native";
        preBuild = "unset AWS_LC_SYS_USE_SYSTEM";
        cargoLock = {
          lockFile = ../native/Cargo.lock;
          outputHashes."ibex-agent-0.1.0" = "sha256-V4tdHZSc3oYRDz0HxMJAjpKVj/iJsl3/ZjHzFeERkGE=";
        };
      };

  workspace = {
    src = source [
      ../workspace.blood
      ../blood-ibex
      ../blood-mcp
      ../sistem-krv
      ../tools/stage.sh
    ];
    strictDeps = true;
    nativeBuildInputs = [ blood ];
    postPatch = ''
      sh tools/stage.sh ${bloodSource} ${native}/lib
    '';
    dontConfigure = true;
    preBuild = ''
      export HOME=$TMPDIR/home BLOOD_OFFLINE=1
      mkdir -p "$HOME"
    '';
  };

  app = stdenvNoCC.mkDerivation (
    workspace
    // {
      pname = "sistem-krv";
      version = "0.1.0";
      nativeBuildInputs = workspace.nativeBuildInputs ++ [ removeReferencesTo ];
      buildPhase = ''
        runHook preBuild
        blood build sistem_krv.main --release -o sistem-krv-bin
        runHook postBuild
      '';
      installPhase = ''
        install -Dm755 sistem-krv-bin $out/bin/sistem-krv
        remove-references-to -t ${rustToolchain} $out/bin/sistem-krv
      '';
      disallowedReferences = [
        rustToolchain
        blood
        native
      ];
      meta = {
        description = "A code-mode MCP server for the Decisions API, written in Blood";
        mainProgram = "sistem-krv";
      };
    }
  );

  units = stdenvNoCC.mkDerivation (
    workspace
    // {
      name = "sistem-krv-units";
      buildPhase = ''
        runHook preBuild
        blood test blood-ibex
        blood test sistem-krv
        runHook postBuild
      '';
      installPhase = "touch $out";
    }
  );

  selftest = runCommand "sistem-krv-selftest" { } ''
    IBEX_TEST_SECRET=1 ${app}/bin/sistem-krv --sandbox-selftest > $out
    grep -qx 'ok: strict OS sandbox active (linux-seccomp-allowlist)' $out
  '';

  stage = writeShellScriptBin "stage" ''
    exec sh tools/stage.sh ${bloodSource} "''${1:-$(nix build --no-link --print-out-paths .#native)/lib}"
  '';

  diff = writeShellScriptBin "diff" ''
    export PATH=${
      lib.makeBinPath [
        python3
        openssl
      ]
    }:$PATH
    export REFERENCE=''${REFERENCE:-${reference}/bin/sistem-jedan}
    export CANDIDATE=''${CANDIDATE:-${app}/bin/sistem-krv}
    exec python3 -B ${../tests}/diff.py "$@"
  '';

  shell = mkShell {
    packages = [
      blood
      rustToolchain
      python3
      openssl
      stage
    ];
  };
in
{
  inherit
    native
    app
    selftest
    units
    shell
    diff
    ;
}
