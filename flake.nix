#
# Copyright (c) 2026 Myur Labs UG (haftungsbeschränkt)
#
# SPDX-License-Identifier: LicenseRef-MyurLabs-Proprietary
#
{
  description = "myurlabs.com: the company site";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";

  outputs = { self, nixpkgs }:
    let
      systems = [ "aarch64-linux" "x86_64-linux" ];
      forAllSystems = nixpkgs.lib.genAttrs systems;

      site = pkgs:
        let inherit (pkgs) lib; in
        pkgs.stdenvNoCC.mkDerivation {
          pname = "myurlabs-com";
          version = lib.trim (builtins.readFile ./VERSION);
          # The pages and what they load; nothing is built.
          src = lib.fileset.toSource {
            root = ./.;
            fileset = lib.fileset.unions [ ./index.html ./impressum ./assets ];
          };
          installPhase = ''
            runHook preInstall
            mkdir -p $out/srv
            cp -r . $out/srv
            runHook postInstall
          '';
          dontFixup = true;
        };
    in
    {
      packages = forAllSystems (system: {
        default = site nixpkgs.legacyPackages.${system};
      });
      checks = forAllSystems (system: {
        build = self.packages.${system}.default;
      });
    };
}
