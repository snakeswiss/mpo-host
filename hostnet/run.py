"""python3 -m hostnet.run proxy|lobbykeys [arguments]: starts a program of the lobby side.

The lobby side (proxy, dollgate, lobbyfilter, wire, lobbykeys) comes compiled, one file for each Python version, and `python3 -m`
starts only modules that are source."""
import importlib
import sys


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    if name not in ("proxy", "lobbykeys"):
        sys.exit(__doc__.split("\n")[0])
    mod = importlib.import_module("hostnet." + name)
    sys.argv = ["hostnet." + name] + sys.argv[2:]
    return mod.main()


if __name__ == "__main__":
    sys.exit(main())
