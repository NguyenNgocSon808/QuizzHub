/* Persistent TCP/NDJSON client transport for QuizzHub (loaded via ctypes). */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#define EXPORT __declspec(dllexport)
typedef SOCKET net_socket;
#define BAD_SOCKET INVALID_SOCKET
#define CLOSE_SOCKET closesocket
#else
#include <fcntl.h>
#include <netdb.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
#define EXPORT __attribute__((visibility("default")))
typedef int net_socket;
#define BAD_SOCKET (-1)
#define CLOSE_SOCKET close
#endif

#define MAX_REQUEST (64U * 1024U)
#define MAX_RESPONSE (8U * 1024U * 1024U)
#ifdef MSG_NOSIGNAL
#define SEND_FLAGS MSG_NOSIGNAL
#else
#define SEND_FLAGS 0
#endif

typedef struct {
    net_socket socket_fd;
    unsigned char *received;
    size_t used;
} qh_client;

static int connect_timed(net_socket fd, const struct addrinfo *address, int timeout_ms) {
#ifdef _WIN32
    u_long mode = 1;
    if (ioctlsocket(fd, FIONBIO, &mode)) return -1;
#else
    int original = fcntl(fd, F_GETFL, 0);
    if (original < 0 || fcntl(fd, F_SETFL, original | O_NONBLOCK)) return -1;
#endif
    int rc = connect(fd, address->ai_addr, (int)address->ai_addrlen);
    if (rc != 0) {
#ifdef _WIN32
        if (WSAGetLastError() != WSAEWOULDBLOCK) return -1;
#else
        if (errno != EINPROGRESS) return -1;
#endif
        fd_set writable;
        struct timeval timeout = {timeout_ms / 1000, (timeout_ms % 1000) * 1000};
        FD_ZERO(&writable);
        FD_SET(fd, &writable);
        if (select((int)fd + 1, NULL, &writable, NULL, &timeout) <= 0) return -1;
        int error = 0;
#ifdef _WIN32
        int size = (int)sizeof(error);
#else
        socklen_t size = (socklen_t)sizeof(error);
#endif
        if (getsockopt(fd, SOL_SOCKET, SO_ERROR, (char *)&error, &size) || error) return -1;
    }
#ifdef _WIN32
    mode = 0;
    return ioctlsocket(fd, FIONBIO, &mode) ? -1 : 0;
#else
    return fcntl(fd, F_SETFL, original);
#endif
}

EXPORT void *qh_open(const char *host, int port, int timeout_ms) {
    char port_text[8];
    struct addrinfo hints;
    struct addrinfo *addresses = NULL;
    struct addrinfo *address = NULL;
    net_socket fd = BAD_SOCKET;
    qh_client *client = NULL;

    if (!host || port < 1 || port > 65535 || timeout_ms < 1) return NULL;
#ifdef _WIN32
    WSADATA data;
    if (WSAStartup(MAKEWORD(2, 2), &data)) return NULL;
#endif
    memset(&hints, 0, sizeof(hints));
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    snprintf(port_text, sizeof(port_text), "%d", port);
    if (getaddrinfo(host, port_text, &hints, &addresses)) {
#ifdef _WIN32
        WSACleanup();
#endif
        return NULL;
    }

    for (address = addresses; address; address = address->ai_next) {
        fd = socket(address->ai_family, address->ai_socktype, address->ai_protocol);
        if (fd == BAD_SOCKET) continue;
#ifdef _WIN32
        DWORD timeout = (DWORD)timeout_ms;
#else
        struct timeval timeout = {timeout_ms / 1000, (timeout_ms % 1000) * 1000};
#endif
        (void)setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, (const char *)&timeout, sizeof(timeout));
        (void)setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, (const char *)&timeout, sizeof(timeout));
        if (connect_timed(fd, address, timeout_ms) == 0) break;
        CLOSE_SOCKET(fd);
        fd = BAD_SOCKET;
    }
    freeaddrinfo(addresses);
    if (fd == BAD_SOCKET) {
#ifdef _WIN32
        WSACleanup();
#endif
        return NULL;
    }

    client = (qh_client *)calloc(1, sizeof(*client));
    if (!client) {
        CLOSE_SOCKET(fd);
#ifdef _WIN32
        WSACleanup();
#endif
        return NULL;
    }
    client->received = (unsigned char *)malloc(MAX_RESPONSE + 1U);
    if (!client->received) {
        CLOSE_SOCKET(fd);
        free(client);
#ifdef _WIN32
        WSACleanup();
#endif
        return NULL;
    }
    client->socket_fd = fd;
    return client;
}

EXPORT int qh_exchange(void *handle, const unsigned char *request, size_t request_size,
                       unsigned char *output, size_t capacity, size_t *output_size) {
    qh_client *client = (qh_client *)handle;
    size_t sent = 0;

    if (!client || !request || !output || !output_size ||
        request_size == 0 || request_size > MAX_REQUEST || request[request_size - 1] != '\n') {
        return -1;
    }

    while (sent < request_size) {
        int n = send(client->socket_fd, (const char *)request + sent, (int)(request_size - sent), SEND_FLAGS);
#ifndef _WIN32
        if (n < 0 && errno == EINTR) continue;
#endif
        if (n <= 0) return -2;
        sent += (size_t)n;
    }

    for (;;) {
        unsigned char *newline = (unsigned char *)memchr(client->received, '\n', client->used);
        if (newline) {
            size_t count = (size_t)(newline - client->received);
            if (count >= MAX_RESPONSE) return -3;
            if (count > capacity) {
                *output_size = count;
                return -4;
            }
            memcpy(output, client->received, count);
            *output_size = count;
            memmove(client->received, newline + 1, client->used - count - 1U);
            client->used -= count + 1U;
            return 0;
        }
        if (client->used >= MAX_RESPONSE) return -3;
        size_t remaining = MAX_RESPONSE - client->used;
        int chunk = (int)(remaining > 65536U ? 65536U : remaining);
        int n = recv(client->socket_fd, (char *)client->received + client->used, chunk, 0);
#ifndef _WIN32
        if (n < 0 && errno == EINTR) continue;
#endif
        if (n <= 0) return -2;
        client->used += (size_t)n;
    }
}

EXPORT int qh_send(void *handle, const unsigned char *request, size_t size) {
    qh_client *client = (qh_client *)handle;
    size_t sent = 0;
    if (!client || !request || size == 0 || size > MAX_REQUEST || request[size - 1] != '\n') return -1;
    while (sent < size) {
        int n = send(client->socket_fd, (const char *)request + sent, (int)(size - sent), SEND_FLAGS);
#ifndef _WIN32
        if (n < 0 && errno == EINTR) continue;
#endif
        if (n <= 0) return -2;
        sent += (size_t)n;
    }
    return 0;
}

/* Receive one complete NDJSON line, including lines arriving while idle.
 * Returns 1 on timeout and retains any partial line for the next call. */
EXPORT int qh_receive(void *handle, unsigned char *output, size_t capacity,
                      size_t *output_size, int timeout_ms) {
    qh_client *client = (qh_client *)handle;
    if (!client || !output || !output_size || timeout_ms < 0) return -1;
    for (;;) {
        unsigned char *newline = (unsigned char *)memchr(client->received, '\n', client->used);
        if (newline) {
            size_t count = (size_t)(newline - client->received);
            if (count >= MAX_RESPONSE) return -3;
            if (count > capacity) { *output_size = count; return -4; }
            memcpy(output, client->received, count); *output_size = count;
            memmove(client->received, newline + 1, client->used - count - 1U);
            client->used -= count + 1U;
            return 0;
        }
        if (client->used >= MAX_RESPONSE) return -3;
        fd_set readable;
        struct timeval timeout = {timeout_ms / 1000, (timeout_ms % 1000) * 1000};
        FD_ZERO(&readable); FD_SET(client->socket_fd, &readable);
        int ready = select((int)client->socket_fd + 1, &readable, NULL, NULL, &timeout);
        if (ready == 0) return 1;
#ifndef _WIN32
        if (ready < 0 && errno == EINTR) continue;
#endif
        if (ready < 0) return -2;
        int n = recv(client->socket_fd, (char *)client->received + client->used,
                     (int)((MAX_RESPONSE - client->used) > 65536U ? 65536U : (MAX_RESPONSE - client->used)), 0);
#ifndef _WIN32
        if (n < 0 && errno == EINTR) continue;
#endif
        if (n <= 0) return -2;
        client->used += (size_t)n;
        timeout_ms = 0;
    }
}
EXPORT void qh_close(void *handle) {
    qh_client *client = (qh_client *)handle;
    if (!client) return;
    CLOSE_SOCKET(client->socket_fd);
    free(client->received);
    free(client);
#ifdef _WIN32
    WSACleanup();
#endif
}
