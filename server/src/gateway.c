/* Multi-threaded TCP/NDJSON gateway for QuizzHub.
 * Networking and IPC framing live in C; business logic and JSON live in Python.
 */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
typedef SOCKET net_socket;
#define BAD_SOCKET INVALID_SOCKET
#define CLOSE_SOCKET closesocket
#define SHUT_BOTH SD_BOTH
static HANDLE child_process, child_input, child_output, child_job;
#else
#include <arpa/inet.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <sys/time.h>
#include <time.h>
#include <sys/wait.h>
#include <unistd.h>
typedef int net_socket;
#define BAD_SOCKET (-1)
#define CLOSE_SOCKET close
#define SHUT_BOTH SHUT_RDWR
static pid_t child_pid = -1;
static int child_input = -1, child_output = -1;
#endif

#define MAX_REQUEST (64U * 1024U)
#define MAX_RESPONSE (8U * 1024U * 1024U)

static pthread_mutex_t ipc_mutex = PTHREAD_MUTEX_INITIALIZER;
static volatile sig_atomic_t running = 1;
static net_socket listener = BAD_SOCKET;

typedef struct client_info { net_socket fd; char ip[64]; uint32_t id; struct client_info *next; } client_info;
static pthread_mutex_t clients_mutex = PTHREAD_MUTEX_INITIALIZER;
static client_info *clients = NULL;
static uint32_t next_client_id = 1;

#ifdef _WIN32
static int write_full(HANDLE fd, const void *buffer, size_t count) {
    const char *cursor = (const char *)buffer;
    while (count) {
        DWORD done = 0;
        DWORD chunk = (DWORD)(count > 65536U ? 65536U : count);
        if (!WriteFile(fd, cursor, chunk, &done, NULL) || !done) return -1;
        cursor += done;
        count -= done;
    }
    return 0;
}

static int read_full(HANDLE fd, void *buffer, size_t count) {
    char *cursor = (char *)buffer;
    ULONGLONG deadline = GetTickCount64() + 10000U;
    while (count) {
        DWORD available = 0;
        DWORD done = 0;
        if (!PeekNamedPipe(fd, NULL, 0, NULL, &available, NULL)) return -1;
        if (!available) {
            if (GetTickCount64() >= deadline) return -1;
            Sleep(5);
            continue;
        }
        DWORD chunk = (DWORD)(count > available ? available : count);
        if (!ReadFile(fd, cursor, chunk, &done, NULL) || !done) return -1;
        cursor += done;
        count -= done;
    }
    return 0;
}

static void stop_child(void) {
    if (child_input) { CloseHandle(child_input); child_input = NULL; }
    if (child_output) { CloseHandle(child_output); child_output = NULL; }
    if (child_process) { TerminateProcess(child_process, 0); CloseHandle(child_process); child_process = NULL; }
    if (child_job) { CloseHandle(child_job); child_job = NULL; }
}

static int start_child(void) {
    SECURITY_ATTRIBUTES sa = {sizeof(sa), NULL, TRUE};
    HANDLE read_stdin = NULL, write_stdout = NULL;
    STARTUPINFOA start = {0};
    PROCESS_INFORMATION process = {0};
    char command[] = "python -m backend.worker";
    char parent_pid[32];
    snprintf(parent_pid, sizeof(parent_pid), "%lu", (unsigned long)GetCurrentProcessId());
    SetEnvironmentVariableA("QUIZZHUB_GATEWAY_PID", parent_pid);
    if (!CreatePipe(&read_stdin, &child_input, &sa, 0)) return -1;
    if (!CreatePipe(&child_output, &write_stdout, &sa, 0)) { stop_child(); return -1; }
    SetHandleInformation(child_input, HANDLE_FLAG_INHERIT, 0);
    SetHandleInformation(child_output, HANDLE_FLAG_INHERIT, 0);
    start.cb = sizeof(start);
    start.dwFlags = STARTF_USESTDHANDLES;
    start.hStdInput = read_stdin;
    start.hStdOutput = write_stdout;
    start.hStdError = GetStdHandle(STD_ERROR_HANDLE);
    if (!CreateProcessA(NULL, command, NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, NULL, &start, &process)) {
        CloseHandle(read_stdin);
        CloseHandle(write_stdout);
        stop_child();
        return -1;
    }
    CloseHandle(read_stdin);
    CloseHandle(write_stdout);
    CloseHandle(process.hThread);
    child_process = process.hProcess;
    child_job = CreateJobObjectA(NULL, NULL);
    if (child_job) {
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits = {0};
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        (void)SetInformationJobObject(child_job, JobObjectExtendedLimitInformation, &limits, sizeof(limits));
        (void)AssignProcessToJobObject(child_job, child_process);
    }
    return 0;
}
#else
static int write_full(int fd, const void *buffer, size_t count) {
    const char *cursor = (const char *)buffer;
    while (count) {
        struct pollfd ready = {fd, POLLOUT, 0};
        int status = poll(&ready, 1, 10000);
        if (status <= 0 || !(ready.revents & POLLOUT)) return -1;
        ssize_t done = write(fd, cursor, count);
        if (done < 0 && (errno == EINTR || errno == EAGAIN)) continue;
        if (done <= 0) return -1;
        cursor += done;
        count -= (size_t)done;
    }
    return 0;
}

static int read_full(int fd, void *buffer, size_t count) {
    char *cursor = (char *)buffer;
    while (count) {
        struct pollfd ready = {fd, POLLIN, 0};
        int status = poll(&ready, 1, 10000);
        if (status <= 0 || !(ready.revents & POLLIN)) return -1;
        ssize_t done = read(fd, cursor, count);
        if (done < 0 && errno == EINTR) continue;
        if (done <= 0) return -1;
        cursor += done;
        count -= (size_t)done;
    }
    return 0;
}

static void stop_child(void) {
    if (child_input >= 0) { close(child_input); child_input = -1; }
    if (child_output >= 0) { close(child_output); child_output = -1; }
    if (child_pid > 0) {
        kill(child_pid, SIGTERM);
        (void)waitpid(child_pid, NULL, 0);
        child_pid = -1;
    }
}

static int start_child(void) {
    int to_child[2], from_child[2];
    if (pipe(to_child)) return -1;
    if (pipe(from_child)) {
        close(to_child[0]);
        close(to_child[1]);
        return -1;
    }
    child_pid = fork();
    if (child_pid < 0) {
        close(to_child[0]); close(to_child[1]);
        close(from_child[0]); close(from_child[1]);
        return -1;
    }
    if (!child_pid) {
        (void)dup2(to_child[0], STDIN_FILENO);
        (void)dup2(from_child[1], STDOUT_FILENO);
        close(to_child[0]); close(to_child[1]);
        close(from_child[0]); close(from_child[1]);
        execlp("python3", "python3", "-m", "backend.worker", (char *)NULL);
        _exit(127);
    }
    close(to_child[0]);
    close(from_child[1]);
    child_input = to_child[1];
    child_output = from_child[0];
    int flags = fcntl(child_input, F_GETFL, 0);
    if (flags >= 0) (void)fcntl(child_input, F_SETFL, flags | O_NONBLOCK);
    return 0;
}
#endif

static int send_all(net_socket fd, const char *data, size_t length) {
    while (length) {
        int n = send(fd, data, (int)(length > 65536U ? 65536U : length), 0);
#ifndef _WIN32
        if (n < 0 && errno == EINTR) continue;
#endif
        if (n <= 0) return -1;
        data += n; length -= (size_t)n;
    }
    return 0;
}
static int send_client(client_info *client, const char *data, size_t length) {
    pthread_mutex_lock(&clients_mutex);
    int result = send_all(client->fd, data, length);
    pthread_mutex_unlock(&clients_mutex);
    return result;
}
static void dispatch_event(uint32_t id, const char *data, size_t length) {
    pthread_mutex_lock(&clients_mutex);
    for (client_info *client = clients; client; client = client->next) {
        if (client->id == id) {
            if (send_all(client->fd, data, length)) (void)shutdown(client->fd, SHUT_BOTH);
            break;
        }
    }
    pthread_mutex_unlock(&clients_mutex);
}
static void send_error(client_info *client, const char *code, const char *message) {
    char buffer[256];
    int n = snprintf(buffer, sizeof(buffer), "{\"type\":\"ERROR\",\"request_id\":null,\"error\":{\"code\":\"%s\",\"message\":\"%s\"}}\n", code, message);
    if (n > 0 && (size_t)n < sizeof(buffer)) (void)send_client(client, buffer, (size_t)n);
}
static void put_length(unsigned char header[4], uint32_t length) {
    header[0] = (unsigned char)(length >> 24); header[1] = (unsigned char)(length >> 16);
    header[2] = (unsigned char)(length >> 8); header[3] = (unsigned char)length;
}
static uint32_t get_length(const unsigned char header[4]) {
    return ((uint32_t)header[0] << 24) | ((uint32_t)header[1] << 16) | ((uint32_t)header[2] << 8) | header[3];
}
static int exchange(const char *request, size_t length, const char *peer_ip, uint32_t client_id, int internal, client_info *reply_to, char **response, size_t *response_length) {
    static const char prefix[] = "{\"peer_ip\":\"";
    static const char middle[] = "\",\"request\":";
    size_t size = sizeof(prefix)-1U + strlen(peer_ip) + sizeof(middle)-1U + length + 100U;
    char *body = (char *)malloc(size);
    unsigned char header[4];
    int ok = -1;
    if (!body) return -1;
    size_t used = 0;
    memcpy(body+used,prefix,sizeof(prefix)-1U); used += sizeof(prefix)-1U;
    memcpy(body+used,peer_ip,strlen(peer_ip)); used += strlen(peer_ip);
    memcpy(body+used,middle,sizeof(middle)-1U); used += sizeof(middle)-1U;
    memcpy(body+used,request,length); used += length;
    int extra = snprintf(body + used, size - used, ",\"connection_id\":%u,\"internal\":%s}", client_id, internal ? "true" : "false");
    if (extra < 0 || (size_t)extra >= size - used) { free(body); return -1; }
    used += (size_t)extra;
    pthread_mutex_lock(&ipc_mutex);
    put_length(header, (uint32_t)used);
    if (write_full(child_input, header, 4U) == 0 && write_full(child_input, body, used) == 0 &&
        read_full(child_output, header, 4U) == 0) {
        uint32_t count = get_length(header);
        if (count >= 4U && count <= MAX_RESPONSE + MAX_REQUEST) {
            char *result = (char *)malloc((size_t)count + 1U);
            if (result && read_full(child_output, result, count) == 0) {
                uint32_t len = get_length((const unsigned char *)result);
                if (len > 0 && len <= count - 4U) {
                    size_t offset = 4U + len;
                    int valid = 1;
                    while (offset < count) {
                        if (count - offset < 8U) { valid = 0; break; }
                        uint32_t id = get_length((const unsigned char *)result + offset);
                        uint32_t event_len = get_length((const unsigned char *)result + offset + 4U);
                        offset += 8U;
                        if (event_len > count - offset) { valid = 0; break; }
                        (void)id;
                        offset += event_len;
                    }
                    if (valid) {
                        offset = 4U + len;
                        while (offset < count) {
                            uint32_t id = get_length((const unsigned char *)result + offset);
                            uint32_t event_len = get_length((const unsigned char *)result + offset + 4U);
                            offset += 8U;
                            dispatch_event(id, result + offset, event_len);
                            offset += event_len;
                        }
                        memmove(result, result + 4U, len);
                        result[len] = '\n'; *response = result; *response_length = len + 1U; ok = 0;
                    }
                }
                if (ok) free(result);
            } else free(result);
        }
    }
    if (!ok && reply_to) {
        if (send_client(reply_to, *response, *response_length)) ok = -2;
        free(*response); *response = NULL;
    }
    if (ok == -1) { stop_child(); (void)start_child(); }
    pthread_mutex_unlock(&ipc_mutex);
    free(body);
    return ok;
}
static void *serve_client(void *arg) {
    client_info *client = (client_info *)arg;
    char *line = (char *)malloc(MAX_REQUEST + 1U);
    size_t used = 0;
    int overflow = 0;
    char chunk[4096];
    if (!line) goto done;
#ifdef _WIN32
    DWORD timeout_ms = 300000U;
    DWORD send_timeout_ms = 2000U;
    (void)setsockopt(client->fd, SOL_SOCKET, SO_SNDTIMEO, (const char *)&send_timeout_ms, sizeof(send_timeout_ms));
    const char *idle_text = getenv("QUIZZHUB_IDLE_TIMEOUT_SEC");
    if (idle_text) {
        long value = strtol(idle_text, NULL, 10);
        if (value >= 1 && value <= 86400) timeout_ms = (DWORD)value * 1000U;
    }
    (void)setsockopt(client->fd, SOL_SOCKET, SO_RCVTIMEO, (const char *)&timeout_ms, sizeof(timeout_ms));
#else
    struct timeval timeout = {300, 0};
    struct timeval send_timeout = {2, 0};
    (void)setsockopt(client->fd, SOL_SOCKET, SO_SNDTIMEO, &send_timeout, sizeof(send_timeout));
    const char *idle_text = getenv("QUIZZHUB_IDLE_TIMEOUT_SEC");
    if (idle_text) {
        long value = strtol(idle_text, NULL, 10);
        if (value >= 1 && value <= 86400) timeout.tv_sec = value;
    }
    (void)setsockopt(client->fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
#endif
    while (running) {
        int n = recv(client->fd, chunk, sizeof(chunk), 0);
#ifndef _WIN32
        if (n < 0 && errno == EINTR) continue;
#endif
        if (n <= 0) break;
        for (int i = 0; i < n; ++i) {
            if (chunk[i] == '\n') {
                if (overflow) send_error(client, "BAD_REQUEST", "Message exceeds 64 KiB");
                else {
                    char *reply = NULL; size_t reply_size = 0;
                    int status = exchange(line, used, client->ip, client->id, 0, client, &reply, &reply_size);
                    if (status == -2) goto done;
                    if (status != 0) send_error(client, "INTERNAL_ERROR", "Python worker unavailable");
                }
                used = 0; overflow = 0;
            } else if (!overflow) {
                if (used < MAX_REQUEST - 1U) line[used++] = chunk[i];
                else overflow = 1;
            }
        }
    }
done:
    pthread_mutex_lock(&clients_mutex);
    client_info **entry = &clients;
    while (*entry && *entry != client) entry = &(*entry)->next;
    if (*entry) *entry = client->next;
    pthread_mutex_unlock(&clients_mutex);
    {
        char *reply = NULL; size_t reply_size = 0;
        (void)exchange("{\"type\":\"__CONNECTION_CLOSED\"}",
                       sizeof("{\"type\":\"__CONNECTION_CLOSED\"}") - 1U,
                       client->ip, client->id, 1, NULL, &reply, &reply_size);
        free(reply);
    }
    free(line); CLOSE_SOCKET(client->fd); free(client);
    return NULL;
}
static void *poll_events(void *unused) {
    (void)unused;
    while (running) {
#ifdef _WIN32
        Sleep(200);
#else
        struct timespec delay = {0, 200000000L};
        nanosleep(&delay, NULL);
#endif
        if (!running) break;
        char *reply = NULL; size_t reply_size = 0;
        const char request[] = "{\"type\":\"__POLL_EVENTS\"}";
        (void)exchange(request, sizeof(request) - 1U, "127.0.0.1", 0, 1, NULL, &reply, &reply_size);
        free(reply);
    }
    return NULL;
}
static void shutdown_server(int signal_number) {
    (void)signal_number;
    running = 0;
    if (listener != BAD_SOCKET) {
        CLOSE_SOCKET(listener);
        listener = BAD_SOCKET;
    }
}

int main(int argc, char **argv) {
    int port = 5050;
    int option = 1;
    struct sockaddr_in address;
#ifdef _WIN32
    WSADATA winsock;
    if (WSAStartup(MAKEWORD(2, 2), &winsock)) return 1;
#endif
    if (argc > 2) return 1;
    if (argc == 2) {
        char *end = NULL;
        long value = strtol(argv[1], &end, 10);
        if (*end || value < 1 || value > 65535) return 1;
        port = (int)value;
    }
    signal(SIGINT, shutdown_server);
    signal(SIGTERM, shutdown_server);
#ifndef _WIN32
    signal(SIGPIPE, SIG_IGN);
#endif
    if (start_child()) {
        fprintf(stderr, "Cannot start Python worker\n");
        return 1;
    }
    listener = socket(AF_INET, SOCK_STREAM, 0);
    if (listener == BAD_SOCKET) {
        stop_child();
        return 1;
    }
    (void)setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, (const char *)&option, sizeof(option));
    memset(&address, 0, sizeof(address));
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_ANY);
    address.sin_port = htons((uint16_t)port);
    if (bind(listener, (struct sockaddr *)&address, sizeof(address)) || listen(listener, SOMAXCONN)) {
        perror("bind/listen");
        shutdown_server(0);
        stop_child();
        return 1;
    }
    printf("QuizzHub C gateway listening on 0.0.0.0:%d\n", port);
    fflush(stdout);

    pthread_t poll_thread;
    if (pthread_create(&poll_thread, NULL, poll_events, NULL)) { shutdown_server(0); stop_child(); return 1; }
    while (running) {
        struct sockaddr_in peer;
#ifdef _WIN32
        int peer_size = sizeof(peer);
#else
        socklen_t peer_size = sizeof(peer);
#endif
        net_socket fd = accept(listener, (struct sockaddr *)&peer, &peer_size);
        if (fd == BAD_SOCKET) { if (!running) break; continue; }
        client_info *info = (client_info *)calloc(1, sizeof(*info));
        if (!info) { CLOSE_SOCKET(fd); continue; }
        info->fd = fd;
        if (!inet_ntop(AF_INET, &peer.sin_addr, info->ip, sizeof(info->ip))) strcpy(info->ip, "127.0.0.1");
        pthread_mutex_lock(&clients_mutex);
        info->id = next_client_id++;
        if (!info->id) info->id = next_client_id++;
        info->next = clients; clients = info;
        pthread_mutex_unlock(&clients_mutex);
        pthread_t thread;
        if (pthread_create(&thread, NULL, serve_client, info)) {
            pthread_mutex_lock(&clients_mutex);
            client_info **entry = &clients;
            while (*entry && *entry != info) entry = &(*entry)->next;
            if (*entry) *entry = info->next;
            pthread_mutex_unlock(&clients_mutex);
            CLOSE_SOCKET(fd); free(info); continue;
        }
        pthread_detach(thread);
    }
    pthread_join(poll_thread, NULL);
    pthread_mutex_lock(&ipc_mutex);
    stop_child();
    pthread_mutex_unlock(&ipc_mutex);
#ifdef _WIN32
    WSACleanup();
#endif
    return 0;
}
