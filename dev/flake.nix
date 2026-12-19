{
  description = "Development inputs of rex-wine-flake";

  # Only the inputs are used: ../flake.nix adds them to its dev partition
  # (flake-module.nix), so users of the flake never lock them. Update them
  # with `nix flake update --flake ./dev`.
  inputs = {
    # Only for the tools below; the packages and checks use ../flake.nix's.
    nixpkgs.url = "github:nixos/nixpkgs/nixos-unstable";
    # For checking the Home Manager module.
    home-manager = {
      url = "github:nix-community/home-manager";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    # Linters and formatters, as pre-commit hooks and a flake check.
    git-hooks = {
      url = "github:cachix/git-hooks.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = _: {};
}
