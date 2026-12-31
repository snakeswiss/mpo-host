#include "ssh.h"
#include "platform.h"
#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#else
#include <arpa/inet.h>
#include <fcntl.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <signal.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>
typedef int SOCKET;
#define INVALID_SOCKET (-1)
#define closesocket close
#endif
#include <libssh2.h>
#include <openssl/crypto.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <vector>

// OpenSSL frees itself at exit() by default. When the program is ended from outside (the X server gone at a logout: Xlib calls
// exit()), the connection's threads may still be in it: a crash in the last moment. The first call into OpenSSL
// says so, before main() on both systems; the system takes the memory back.
static const int kKeepOpenSsl = OPENSSL_init_crypto(OPENSSL_INIT_NO_ATEXIT, nullptr);

void Ssh::GlobalInit() {
    (void)kKeepOpenSsl;
    static std::once_flag once;
    std::call_once(once, [] {
#ifdef _WIN32
        WSADATA w;
        WSAStartup(MAKEWORD(2, 2), &w);
#else
        signal(SIGPIPE, SIG_IGN);                     // a write on a closed link: an error, not the end of the program
#endif
        libssh2_init(0);
    });
}

static void SetBlocking(SOCKET s, bool on) {
#ifdef _WIN32
    u_long nb = on ? 0 : 1;
    ioctlsocket(s, FIONBIO, &nb);
#else
    const int fl = fcntl(s, F_GETFL, 0);
    fcntl(s, F_SETFL, on ? fl & ~O_NONBLOCK : fl | O_NONBLOCK);
#endif
}

std::string ShellQuote(const std::string& s) {
    std::string o = "'";
    for (char c : s) { if (c == '\'') o += "'\\''"; else o += c; }
    return o + "'";
}

std::string Base64(const unsigned char* p, size_t n, bool pad) {
    static const char* t = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string o;
    for (size_t i = 0; i < n; i += 3) {
        const unsigned v = (unsigned)p[i] << 16 | (i + 1 < n ? (unsigned)p[i + 1] << 8 : 0) | (i + 2 < n ? p[i + 2] : 0);
        o += t[v >> 18 & 63]; o += t[v >> 12 & 63];
        if (i + 1 < n) o += t[v >> 6 & 63]; else if (pad) o += '=';
        if (i + 2 < n) o += t[v & 63]; else if (pad) o += '=';
    }
    return o;
}

Ssh::Ssh() { GlobalInit(); }
Ssh::~Ssh() { Close(); }

// text: "@key|arg" (TrMsg shows it in the program's language)
void Ssh::Fail(SshErr e, const std::string& text) {
    err_ = e;
    errText_ = text;
}

void Ssh::Close() {
    if (session_) {
        libssh2_session_disconnect(session_, "bye");
        libssh2_session_free(session_);
        session_ = nullptr;
    }
    if (sock_ != (uintptr_t)~0ull) { closesocket((SOCKET)sock_); sock_ = (uintptr_t)~0ull; }
    authed_ = false;
}

static SOCKET ConnectTcp(const std::string& host, int port, int timeoutMs, SshErr& err, std::string& text) {
    addrinfo hints{}, *res = nullptr;
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    char ps[16];
    snprintf(ps, sizeof ps, "%d", port);
    if (getaddrinfo(host.c_str(), ps, &hints, &res) != 0 || !res) { err = SshErr::Resolve; text = "@se_resolve|" + host; return INVALID_SOCKET; }
    SOCKET s = INVALID_SOCKET;
    for (addrinfo* a = res; a; a = a->ai_next) {
        s = socket(a->ai_family, a->ai_socktype, a->ai_protocol);
        if (s == INVALID_SOCKET) continue;
#ifdef _WIN32
        // Windows keeps 64 KB on their way for a socket that does not wait (libssh2 makes it one): 0.6 MB/s to a server 100 ms away. The
        // server's own window is 2 MB. Linux sets its buffer by itself, and a value of ours would stop that.
        { int room = 4 << 20; setsockopt(s, SOL_SOCKET, SO_SNDBUF, (const char*)&room, sizeof room); }
#endif
#ifdef __APPLE__
        { int one = 1; setsockopt(s, SOL_SOCKET, SO_NOSIGPIPE, &one, sizeof one); }
#endif
        SetBlocking(s, false);
        connect(s, a->ai_addr, (int)a->ai_addrlen);
        fd_set w, e;
        FD_ZERO(&w); FD_SET(s, &w); FD_ZERO(&e); FD_SET(s, &e);
        timeval tv{timeoutMs / 1000, (timeoutMs % 1000) * 1000};
        int ok = 0;
        socklen_t len = sizeof ok;
        if (select((int)s + 1, nullptr, &w, &e, &tv) > 0 && FD_ISSET(s, &w) && getsockopt(s, SOL_SOCKET, SO_ERROR, (char*)&ok, &len) == 0 && ok == 0) {
            SetBlocking(s, true);
            int one = 1;
            setsockopt(s, IPPROTO_TCP, TCP_NODELAY, (const char*)&one, sizeof one);
            break;
        }
        closesocket(s);
        s = INVALID_SOCKET;
    }
    freeaddrinfo(res);
    if (s == INVALID_SOCKET) { err = SshErr::Connect; text = "@se_reach|" + host + ":" + ps; }
    return s;
}

// keyboard-interactive: every prompt answered with the password
static thread_local const char* tKbdPassword = nullptr;
static void KbdAnswer(const char*, int, const char*, int, int n, const LIBSSH2_USERAUTH_KBDINT_PROMPT*, LIBSSH2_USERAUTH_KBDINT_RESPONSE* r, void**) {
    for (int i = 0; i < n; ++i) {
        const size_t len = tKbdPassword ? strlen(tKbdPassword) : 0;
        r[i].text = (char*)malloc(len + 1);
        if (r[i].text) memcpy(r[i].text, tKbdPassword ? tKbdPassword : "", len + 1);
        r[i].length = (unsigned)len;
    }
}

bool Ssh::Open(const SshConfig& cfg, int timeoutMs) {
    Close();
    err_ = SshErr::None; errText_.clear(); fp_.clear();
    SshErr e = SshErr::None;
    std::string t;
    SOCKET s = ConnectTcp(cfg.host, cfg.port, timeoutMs, e, t);
    if (s == INVALID_SOCKET) { Fail(e, t); return false; }
    sock_ = (uintptr_t)s;
    session_ = libssh2_session_init();
    if (!session_) { Fail(SshErr::Handshake, "@se_session"); Close(); return false; }
    libssh2_session_set_blocking(session_, 1);
    libssh2_session_set_timeout(session_, timeoutMs);
    if (libssh2_session_handshake(session_, s)) { Fail(SshErr::Handshake, "@se_handshake"); Close(); return false; }
    const char* h = libssh2_hostkey_hash(session_, LIBSSH2_HOSTKEY_HASH_SHA256);
    if (!h) { Fail(SshErr::Handshake, "@se_nohostkey"); Close(); return false; }
    std::string b = Base64((const unsigned char*)h, 32, false);
    fp_ = "SHA256:" + b;
    if (cfg.trustedFp.empty()) { Fail(SshErr::HostKeyUnknown, "@se_untrusted"); Close(); return false; }
    if (cfg.trustedFp != fp_) { Fail(SshErr::HostKeyChanged, "@se_keychanged"); Close(); return false; }
    // Why a sign-in failed, told apart: no answer in time (a busy server: tried again), the connection ended while the answer was
    // awaited (a cut link, or a server that hangs up instead of refusing), the key file itself, or a refusal. libssh2 gives an ended
    // connection the code of a refusal with some methods; its words tell them apart.
    enum { REFUSED, SILENT, ENDED, KEY_FILE };
    const auto reason = [this](int r) {
        if (r == LIBSSH2_ERROR_TIMEOUT || r == LIBSSH2_ERROR_SOCKET_TIMEOUT || r == LIBSSH2_ERROR_EAGAIN) return (int)SILENT;
        if (r == LIBSSH2_ERROR_SOCKET_DISCONNECT || r == LIBSSH2_ERROR_SOCKET_SEND || r == LIBSSH2_ERROR_SOCKET_RECV || r == LIBSSH2_ERROR_SOCKET_NONE) return (int)ENDED;
        if (r == LIBSSH2_ERROR_FILE) return (int)KEY_FILE;
        char* words = nullptr;
        libssh2_session_last_error(session_, &words, nullptr, 0);
        return words && strstr(words, "Waiting for") ? (int)ENDED : (int)REFUSED;
    };
    int rc, why = REFUSED;
    if (cfg.useKey) {
        const std::string key = plat::ExpandHome(cfg.keyPath);
        rc = libssh2_userauth_publickey_fromfile(session_, cfg.user.c_str(), nullptr, key.c_str(), cfg.keyPass.empty() ? nullptr : cfg.keyPass.c_str());
        if (rc) why = reason(rc);
    } else {
        rc = libssh2_userauth_password(session_, cfg.user.c_str(), cfg.password.c_str());
        if (rc) why = reason(rc);
        if (rc && why == REFUSED) {
            const char* methods = libssh2_userauth_list(session_, cfg.user.c_str(), (unsigned)cfg.user.size());
            if (methods && strstr(methods, "keyboard-interactive")) {
                tKbdPassword = cfg.password.c_str();
                rc = libssh2_userauth_keyboard_interactive(session_, cfg.user.c_str(), &KbdAnswer);
                tKbdPassword = nullptr;
                if (rc) why = reason(rc);
            }
        }
    }
    if (rc) {
        if (why == SILENT) Fail(SshErr::Handshake, "@se_handshake");
        else if (why == ENDED) Fail(SshErr::AuthEnded, "@se_auth_ended");
        else Fail(SshErr::Auth, why == KEY_FILE ? "@se_key_file" : cfg.useKey ? "@se_key_refused" : "@se_pw_refused");
        Close();
        return false;
    }
    // no keepalives here: with one set, libssh2's blocking calls give up ("Timed out waiting on
    // socket") as soon as the next keepalive is due, a command quiet for a few seconds included;
    // Stream sends its own
    libssh2_keepalive_config(session_, 1, 0);
    authed_ = true;
    return true;
}

bool Ssh::WaitSocket(int timeoutMs) {
    fd_set r, w;
    FD_ZERO(&r); FD_ZERO(&w);
    const int dir = libssh2_session_block_directions(session_);
    if (dir & LIBSSH2_SESSION_BLOCK_INBOUND) FD_SET((SOCKET)sock_, &r);
    if (dir & LIBSSH2_SESSION_BLOCK_OUTBOUND) FD_SET((SOCKET)sock_, &w);
    timeval tv{timeoutMs / 1000, (timeoutMs % 1000) * 1000};
    return select((int)(SOCKET)sock_ + 1, &r, &w, nullptr, &tv) > 0;
}

int Ssh::Exec(const std::string& cmd, const std::string& input, std::string& out, std::string* errOut, int timeoutMs) {
    out.clear();
    if (errOut) errOut->clear();
    if (!IsOpen()) { Fail(SshErr::Channel, "@se_notconn"); return -1; }
    libssh2_session_set_timeout(session_, timeoutMs);
    LIBSSH2_CHANNEL* ch = libssh2_channel_open_session(session_);
    if (!ch) { Fail(SshErr::Channel, "@se_channel"); Close(); return -1; }
    if (libssh2_channel_exec(ch, cmd.c_str())) { Fail(SshErr::Channel, "@se_exec"); libssh2_channel_free(ch); Close(); return -1; }
    size_t off = 0;
    while (off < input.size()) {
        ssize_t n = libssh2_channel_write(ch, input.data() + off, input.size() - off);
        if (n < 0) break;
        off += (size_t)n;
    }
    libssh2_channel_send_eof(ch);
    // from here the command runs: a failure is -2 (its end not seen), not to be run again blindly
    char buf[16384];
    for (;;) {
        ssize_t n = libssh2_channel_read(ch, buf, sizeof buf);
        if (n > 0) { out.append(buf, (size_t)n); continue; }
        if (n == LIBSSH2_ERROR_TIMEOUT) { Fail(SshErr::Timeout, "@se_timeout"); libssh2_channel_free(ch); Close(); return -2; }
        if (n < 0) { Fail(SshErr::Io, "@se_read"); libssh2_channel_free(ch); Close(); return -2; }
        break;
    }
    for (;;) {
        ssize_t n = libssh2_channel_read_stderr(ch, buf, sizeof buf);
        if (n > 0) { if (errOut) errOut->append(buf, (size_t)n); continue; }
        break;
    }
    libssh2_channel_close(ch);
    libssh2_channel_wait_closed(ch);
    const int status = libssh2_channel_get_exit_status(ch);
    libssh2_channel_free(ch);
    return status;
}

static std::string Lower(std::string s) { for (char& c : s) if (c >= 'A' && c <= 'Z') c += 32; return s; }

bool Ssh::PasswordExpired() {
    std::string out, err;
    if (Exec("true", "", out, &err, 20000) <= 0) return false;
    // sshd's own words (session.c do_pwchange), pam_unix's
    const std::string t = Lower(out + err);
    return t.find("password change required") != std::string::npos || t.find("password has expired") != std::string::npos ||
           t.find("required to change your password") != std::string::npos;
}

bool Ssh::ChangePassword(const std::string& old, const std::string& now, std::string& why) {
    why.clear();
    if (!IsOpen()) { why = errText_; return false; }
    libssh2_session_set_timeout(session_, 20000);
    LIBSSH2_CHANNEL* ch = libssh2_channel_open_session(session_);
    if (!ch) { Fail(SshErr::Channel, "@se_channel"); why = errText_; return false; }
    // (with a terminal, sshd runs `passwd` in place of the command)
    if (libssh2_channel_request_pty(ch, "dumb") || libssh2_channel_exec(ch, "true")) { Fail(SshErr::Channel, "@se_exec"); why = errText_; libssh2_channel_free(ch); return false; }
    libssh2_session_set_blocking(session_, 0);
    std::string text;                                  // since the last answer
    std::string last;                                  // the last line that is no question: why it says no
    int asked = 0;
    const uint64_t start = plat::TickMs();
    char buf[2048];
    while (plat::TickMs() - start < 40000) {
        const ssize_t n = libssh2_channel_read(ch, buf, sizeof buf);
        if (n == LIBSSH2_ERROR_EAGAIN || (n == 0 && !libssh2_channel_eof(ch))) { WaitSocket(200); continue; }
        if (n <= 0) break;
        text.append(buf, (size_t)n);
        const size_t nl = text.find_last_of("\r\n");
        const std::string line = Lower(nl == std::string::npos ? text : text.substr(nl + 1));
        size_t end = line.find_last_not_of(' ');
        if (end == std::string::npos || line[end] != ':' || line.find("password") == std::string::npos) continue;
        if (nl != std::string::npos) { const std::string l = SshLastLine(text.substr(0, nl)); if (!l.empty()) last = l; }
        const bool isNew = line.find("new") != std::string::npos || line.find("retype") != std::string::npos || line.find("again") != std::string::npos;
        if (++asked > 5) break;                        // (it asks again and again: it does not take it)
        const std::string answer = (isNew ? now : old) + "\n";
        for (size_t off = 0; off < answer.size();) {
            const ssize_t w = libssh2_channel_write(ch, answer.data() + off, answer.size() - off);
            if (w == LIBSSH2_ERROR_EAGAIN) { WaitSocket(200); continue; }
            if (w < 0) break;
            off += (size_t)w;
        }
        text.clear();
    }
    const bool ended = libssh2_channel_eof(ch) != 0;
    libssh2_session_set_blocking(session_, 1);
    libssh2_channel_close(ch);
    if (ended) libssh2_channel_wait_closed(ch);
    const int status = ended ? libssh2_channel_get_exit_status(ch) : -1;
    libssh2_channel_free(ch);
    if (ended && status == 0 && asked >= 2) return true;
    const std::string l = SshLastLine(text);
    why = !l.empty() ? l : !last.empty() ? last : "?";
    for (char& c : why) if (c == '|') c = ' ';
    return false;
}

bool Ssh::Stream(const std::string& cmd, const std::function<bool(const std::string&)>& onLine, const std::atomic<bool>& stop, int idleTimeoutMs,
                 const std::string& input) {
    if (!IsOpen()) { Fail(SshErr::Channel, "@se_notconn"); return false; }
    LIBSSH2_CHANNEL* ch = libssh2_channel_open_session(session_);
    if (!ch) { Fail(SshErr::Channel, "@se_channel"); Close(); return false; }
    if (libssh2_channel_exec(ch, cmd.c_str())) { Fail(SshErr::Channel, "@se_exec"); libssh2_channel_free(ch); Close(); return false; }
    for (size_t off = 0; off < input.size();) {
        const ssize_t n = libssh2_channel_write(ch, input.data() + off, input.size() - off);
        if (n < 0) break;
        off += (size_t)n;
    }
    libssh2_channel_send_eof(ch);
    libssh2_session_set_blocking(session_, 0);
    libssh2_keepalive_config(session_, 1, 15);      // a quiet command keeps the link (and NAT) alive; sent below
    std::string pending;
    char buf[16384];
    uint64_t last = plat::TickMs();
    bool ok = true;
    while (!stop) {
        ssize_t n = libssh2_channel_read(ch, buf, sizeof buf);
        if (n > 0) {
            last = plat::TickMs();
            pending.append(buf, (size_t)n);
            size_t nl;
            while ((nl = pending.find('\n')) != std::string::npos) {
                std::string line = pending.substr(0, nl);
                pending.erase(0, nl + 1);
                if (!onLine(line)) { ok = true; goto done; }
            }
            continue;
        }
        if (n == LIBSSH2_ERROR_EAGAIN) {
            int next = 0;
            libssh2_keepalive_send(session_, &next);
            if (plat::TickMs() - last > (uint64_t)idleTimeoutMs) { Fail(SshErr::Timeout, "@se_nodata"); ok = false; break; }
            WaitSocket(250);
            continue;
        }
        if (n == 0) {
            if (libssh2_channel_eof(ch)) { Fail(SshErr::Io, "@se_ended"); ok = false; break; }
            WaitSocket(250);
            continue;
        }
        Fail(SshErr::Io, "@se_lost");
        ok = false;
        break;
    }
done:
    libssh2_keepalive_config(session_, 1, 0);
    libssh2_session_set_blocking(session_, 1);
    if (ok || stop) {
        libssh2_channel_close(ch);
        libssh2_channel_free(ch);
        return true;
    }
    libssh2_channel_free(ch);
    Close();
    return false;
}

int Ssh::Send(const std::string& cmd, uint64_t total, const std::function<size_t(char*, size_t)>& read, std::string& out, std::string& errOut,
              const std::function<void(uint64_t, uint64_t)>& progress, const std::atomic<bool>& cancel) {
    out.clear();
    errOut.clear();
    if (!IsOpen()) { Fail(SshErr::Channel, "@se_notconn"); return -1; }
    libssh2_session_set_timeout(session_, 60000);
    LIBSSH2_CHANNEL* ch = libssh2_channel_open_session(session_);
    if (!ch) { Fail(SshErr::Channel, "@se_channel"); Close(); return -1; }
    if (libssh2_channel_exec(ch, cmd.c_str())) { Fail(SshErr::Channel, "@se_exec"); libssh2_channel_free(ch); Close(); return -1; }
    std::vector<char> buf(1 << 20);
    uint64_t done = 0;
    int end = 0;
    while (done < total && !end) {
        if (cancel) { Fail(SshErr::Cancelled, "@se_cancelled"); end = -3; break; }
        const size_t n = read(buf.data(), (size_t)std::min<uint64_t>(buf.size(), total - done));
        if (!n) { Fail(SshErr::Io, "@se_localread"); end = -4; break; }
        for (size_t off = 0; off < n;) {
            const ssize_t w = libssh2_channel_write(ch, buf.data() + off, n - off);
            if (w < 0) {
                // (the command ended before it had read everything: a full disk, no right to write; its words are read below)
                if (!libssh2_channel_eof(ch)) { Fail(SshErr::Io, "@se_upload"); end = -2; }
                total = done;
                break;
            }
            off += (size_t)w;
        }
        done += n;
        if (progress && !end) progress(std::min(done, total), total);
    }
    if (end) { libssh2_channel_free(ch); Close(); return end; }      // (closed: the command must not take a part for the whole)
    libssh2_channel_send_eof(ch);
    libssh2_session_set_timeout(session_, 600000);                     // (a slow disk writes the last of it)
    char rd[4096];
    for (int stream = 0; stream < 2; ++stream)
        for (;;) {
            const ssize_t n = libssh2_channel_read_ex(ch, stream ? SSH_EXTENDED_DATA_STDERR : 0, rd, sizeof rd);
            if (n < 0 && !stream) { Fail(SshErr::Io, "@se_read"); libssh2_channel_free(ch); Close(); return -2; }
            if (n <= 0) break;
            (stream ? errOut : out).append(rd, (size_t)n);
        }
    libssh2_channel_close(ch);
    libssh2_channel_wait_closed(ch);
    const int status = libssh2_channel_get_exit_status(ch);
    libssh2_channel_free(ch);
    return status;
}

// a command's last words, for a message: one line, no '|'
std::string SshLastLine(std::string e) {
    while (!e.empty() && (e.back() == '\n' || e.back() == '\r' || e.back() == ' ')) e.pop_back();
    const size_t nl = e.rfind('\n');
    if (nl != std::string::npos) e.erase(0, nl + 1);
    for (char& c : e) if (c == '|') c = ' ';
    return e.substr(0, 160);
}

bool Ssh::Put(uint64_t total, const std::function<size_t(char*, size_t)>& read, const std::string& remotePath, int mode,
              const std::function<void(uint64_t, uint64_t)>& progress, const std::atomic<bool>& cancel, uint64_t from) {
    char m[8];
    snprintf(m, sizeof m, "%04o", mode & 0777);
    const std::string q = ShellQuote(remotePath);
    std::string out, err;
    const int rc = Send("sh -c " + ShellQuote("umask 077; cat " + std::string(from ? ">> " : "> ") + q + " && chmod " + m + " " + q + " && echo MPOHOST_SENT=$(wc -c < " + q + ")"), total,
                        read, out, err, progress, cancel);
    if (rc < 0) return false;
    // the server's own count of what it wrote
    const size_t at = out.rfind("MPOHOST_SENT=");
    if (rc == 0 && at != std::string::npos && strtoull(out.c_str() + at + 13, nullptr, 10) == from + total) return true;
    const std::string words = SshLastLine(err);
    Fail(SshErr::Io, "@se_send|" + remotePath + (words.empty() ? "" : " (" + words + ")"));
    return false;
}

bool Ssh::Upload(const std::string& localPath, const std::string& remotePath, int mode,
                 const std::function<void(uint64_t, uint64_t)>& progress, const std::atomic<bool>& cancel, uint64_t from) {
    if (!IsOpen()) { Fail(SshErr::Channel, "@se_notconn"); return false; }
    FILE* f = plat::Open(localPath, "rb");
    if (!f) { Fail(SshErr::Io, "@se_localread"); return false; }
    const uint64_t size = plat::FileSize(localPath);
    if (from > size || !plat::Seek(f, from)) { fclose(f); Fail(SshErr::Io, "@se_localread"); return false; }
    const bool ok = Put(size - from, [f](char* to, size_t n) { return fread(to, 1, n, f); }, remotePath, mode, progress, cancel, from);
    fclose(f);
    return ok;
}

bool Ssh::UploadData(const std::string& data, const std::string& remotePath, int mode, const std::atomic<bool>& cancel) {
    size_t at = 0;
    return Put(data.size(), [&](char* to, size_t n) { const size_t k = std::min(n, data.size() - at); memcpy(to, data.data() + at, k); at += k; return k; },
               remotePath, mode, nullptr, cancel);
}
