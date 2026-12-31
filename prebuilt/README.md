# Compiled parts

Three parts of MPO Host come compiled, not as source:

- the lobby side (`hostnet/`): what stands between a host's game and SaveMGO's lobby, and the dolls' own lobby;
- the save code (`tools/units/`): soldier records, save files;
- what loads SaveMGO's custom maps (`custommaps/`): one object file that the server's build links into the host program.

`hostnet/` and `tools/units/` have one file for each module and Python version (3.10 to 3.13); Python loads the one that fits. All
of it is for Linux x86-64 (Ubuntu 22.04 and later, Debian 12 and later).

They hold none of the lobby's keys and none of the game's data: the server reads those from the owner's own disc when MPO Host is
installed.

Copyright (c) 2026 SaveMGO. You may use these files with MPO Host and pass them on unchanged with it. The rest of the
repository is under the GPL (`LICENSE`).
