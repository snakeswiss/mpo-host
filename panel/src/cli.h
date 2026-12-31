// The program's command-line tools (no window): the disc extraction and the decoders' checks on loose files.
//   MPO-Host --extract <disc image> <cache folder>     what OPTIONS, DISC IMAGES does, printed
//   MPO-Host --probe <file> <out folder>               a _zar / DAR, cache.qar, TXP, slot.dat or SEP file decoded
//                                                       (pictures as PNG, sound samples as WAV), for the proofs
//   MPO-Host --own-sounds <out folder>                 the program's own synthesised menu sounds as WAV files
//   MPO-Host --agent-check <user>@<address>[:<port>] (--key <file> | --password-env <VAR>) [--trust] [--install]
//                                                       the server back end (the pages' calls) step by step (live_check.cpp)
//   MPO-Host --pack <server package folder> <out.tar>   what an installation sends (packstream.h), for the tests
//   MPO-Host --report-test <folder>                    the problem report made of invented private data, masked and not (report.h;
//                                                       tests/panel/check_report.py opens both)
// Returns -1 when the command line holds none of them (the window opens).
#pragma once
int CliMain(int argc, char** argv);
