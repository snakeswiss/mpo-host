// The server package as one stream of tar (packstream.cpp), for `tar -x` on the server: the archive that comes with the
// program (server.tar.gz, made with the package's own file modes), or a folder packed while it is sent: every file at any
// depth, only __pycache__ left out. Nothing is written on this PC.
#pragma once
#include <cstdint>
#include <cstdio>
#include <memory>
#include <string>
#include <vector>

class PackStream {
public:
    ~PackStream();
    bool Open(const std::string& path);              // a server.tar.gz, or a folder holding install.sh; false: neither
    bool Packed() const { return gz_; }              // gzip (tar -xz)
    uint64_t Total() const { return total_; }        // the stream's bytes
    int Files() const { return files_; }             // the folder's files (0: an archive, not opened here)
    size_t Read(char* to, size_t n);                 // the next bytes; 0: the end, or Error()
    const std::string& Error() const { return error_; }   // the file that could not be read
private:
    struct Item { std::string local, name; uint64_t size; int mode; };   // local "": an empty folder
    bool Next();
    std::vector<Item> items_;
    size_t at_ = 0;
    int files_ = 0;
    std::string pending_;                            // headers and padding
    size_t pendingAt_ = 0;
    FILE* f_ = nullptr;
    uint64_t left_ = 0;                              // of the file open
    uint64_t total_ = 0;
    bool gz_ = false, ended_ = false;
    std::string error_;
};

// the package's version line ("build 1.00 beta 3 <12 hex>"): VERSION in its folder, server.version beside server.tar.gz
std::string PackVersion(const std::string& path);

// one file of the package's top folder (mgo1.sh), as text; "" when it has none
std::string PackFile(const std::string& path, const std::string& name);

// --pack <folder> <out.tar>: that stream in a file (the tests)
int PackTo(const std::string& folder, const std::string& out);
