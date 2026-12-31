// .zip files written and read in memory, .tar.gz read (zipstore.cpp): the owner's save sent to the server (savezip.cpp),
// the problem report (report.cpp).
#pragma once
#include <string>
#include <utility>
#include <vector>

using FileList = std::vector<std::pair<std::string, std::string>>;   // a path with '/', the file's bytes

// the files as a .zip; pack: deflated (a text of a report), else stored (a save is small already)
std::string ZipFiles(const FileList& files, bool pack);
// a .zip of ZipFiles read back: every entry by the central directory, its CRC checked; false: not such a file
bool UnzipFiles(const std::string& zip, FileList& files);
// the plain files of a .tar.gz (the agent's support-bundle), the folders left out; false: damaged
bool UntarGz(const std::string& gz, FileList& files);
std::string FromBase64Text(const std::string& b64);
