// SSH to the server (libssh2 + OpenSSL): connect, sign in, run commands, send files.
#pragma once
#include <atomic>
#include <cstdint>
#include <functional>
#include <string>

struct SshConfig {
    std::string host;                 // DNS name or IP
    int port = 22;
    std::string user = "root";
    bool useKey = false;
    std::string password;
    std::string newPassword;          // the server wants another password before anything else: this one ("": not given yet)
    std::string keyPath, keyPass;
    std::string trustedFp;            // "SHA256:..." accepted before; empty: not known yet
};

enum class SshErr { None, Resolve, Connect, Handshake, HostKeyUnknown, HostKeyChanged, Auth, AuthEnded, Channel, Timeout, Io, Cancelled };

class Ssh {
public:
    Ssh();
    ~Ssh();
    Ssh(const Ssh&) = delete;
    Ssh& operator=(const Ssh&) = delete;

    // connects and signs in; on HostKeyUnknown / HostKeyChanged, fingerprint() holds the server's key
    bool Open(const SshConfig& cfg, int timeoutMs = 10000);
    void Close();
    bool IsOpen() const { return session_ != nullptr && authed_; }
    SshErr err() const { return err_; }
    const std::string& errText() const { return errText_; }
    const std::string& fingerprint() const { return fp_; }

    // runs a command; its stdin gets `input`; returns the exit status (-1: not run; -2: started,
    // its end not seen: the connection was lost or it did not answer in time)
    int Exec(const std::string& cmd, const std::string& input, std::string& out, std::string* errOut = nullptr, int timeoutMs = 60000);
    // signed in, but the server runs nothing before this user has a new password (a new server's first sign-in)
    bool PasswordExpired();
    // gives it one, as `passwd` asks for it on a terminal; false: why (the server's last words). Sign in again after it.
    bool ChangePassword(const std::string& old, const std::string& now, std::string& why);
    // runs a command and hands each line of its output to onLine until it ends, onLine returns false or stop is set
    // (its stdin gets `input`)
    bool Stream(const std::string& cmd, const std::function<bool(const std::string&)>& onLine, const std::atomic<bool>& stop, int idleTimeoutMs = 15000,
                const std::string& input = "");
    // runs a command and gives it `total` bytes on its stdin, as `read` hands them over (0: no more); its exit status, or -1 not
    // run, -2 its end not seen, -3 stopped by `cancel`, -4 `read` gave fewer bytes than said
    int Send(const std::string& cmd, uint64_t total, const std::function<size_t(char*, size_t)>& read, std::string& out, std::string& errOut,
             const std::function<void(uint64_t, uint64_t)>& progress, const std::atomic<bool>& cancel);
    // sends a file, through the server's `cat` (scp fails when the user's shell start-up file prints a line; some servers have
    // no scp): the size is checked at the end; progress(done, total). from: so many bytes are there already, the rest is sent behind them
    bool Upload(const std::string& localPath, const std::string& remotePath, int mode,
                const std::function<void(uint64_t, uint64_t)>& progress, const std::atomic<bool>& cancel, uint64_t from = 0);

    // the same with bytes that `read` hands over (0: it cannot go on), `total` of them
    bool UploadStream(uint64_t total, const std::function<size_t(char*, size_t)>& read, const std::string& remotePath, int mode,
                      const std::function<void(uint64_t, uint64_t)>& progress, const std::atomic<bool>& cancel, uint64_t from = 0) { return Put(total, read, remotePath, mode, progress, cancel, from); }
    // the same with bytes of this program's memory (the owner's save: never in a file of ours on this PC)
    bool UploadData(const std::string& data, const std::string& remotePath, int mode, const std::atomic<bool>& cancel);

    static void GlobalInit();

private:
    void Fail(SshErr e, const std::string& text);
    bool Put(uint64_t total, const std::function<size_t(char*, size_t)>& read, const std::string& remotePath, int mode,
             const std::function<void(uint64_t, uint64_t)>& progress, const std::atomic<bool>& cancel, uint64_t from = 0);
    bool WaitSocket(int timeoutMs);
    uintptr_t sock_ = (uintptr_t)~0ull;
    struct _LIBSSH2_SESSION* session_ = nullptr;
    bool authed_ = false;
    SshErr err_ = SshErr::None;
    std::string errText_, fp_;
};

std::string ShellQuote(const std::string& s);
std::string SshLastLine(std::string text);            // a command's last words, for a message
std::string Base64(const unsigned char* p, size_t n, bool pad = true);
