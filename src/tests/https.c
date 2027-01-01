/* A web server for the tests, on a free port of this machine, until the test's process ends.

   /echo tells what was asked, as JSON. /status/<code> answers with this status, /to?<url> sends to another address and
   /around to itself. /half ends its answer in the middle, /chunk in the middle of a chunk, and /slow never answers. */
#include <arpa/inet.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <unistd.h>

/* Of OpenSSL, which lite links. A package can't read the headers of another one. */
typedef struct ssl_ctx_st SSL_CTX;
typedef struct ssl_st SSL;
const void *TLS_server_method(void);
SSL_CTX *SSL_CTX_new(const void *method);
int SSL_CTX_use_certificate_chain_file(SSL_CTX *context, const char *file);
int SSL_CTX_use_PrivateKey_file(SSL_CTX *context, const char *file, int type);
SSL *SSL_new(SSL_CTX *context);
void SSL_free(SSL *ssl);
int SSL_set_fd(SSL *ssl, int fd);
int SSL_accept(SSL *ssl);
int SSL_read(SSL *ssl, void *to, int most);
int SSL_write(SSL *ssl, const void *from, int size);
enum { SSL_FILETYPE_PEM = 1 };

enum { MOST = 65536 };
typedef struct { int fd; SSL_CTX *context; } Server;
typedef struct { int fd; SSL *ssl; } Client;

static int gets(Client *c, char *to, int most) { return c->ssl ? SSL_read(c->ssl, to, most) : (int)read(c->fd, to, (size_t)most); }

static void puts_all(Client *c, const char *from, size_t size) {
  while (size) {
    int n = c->ssl ? SSL_write(c->ssl, from, (int)size) : (int)write(c->fd, from, size);
    if (n <= 0) return;
    from += n, size -= (size_t)n;
  }
}

/* Appends it as a text in JSON. */
static void quoted(FILE *out, const char *from, size_t size) {
  fputc('"', out);
  for (size_t i = 0; i < size; i++) {
    unsigned char b = (unsigned char)from[i];
    if (b == '"' || b == '\\') fprintf(out, "\\%c", b);
    else if (b < 32 || b > 126) fprintf(out, "\\u%04x", b);
    else fputc(b, out);
  }
  fputc('"', out);
}

static const char CHUNK[] = "HTTP/1.1 200 It\r\nTransfer-Encoding: chunked\r\n\r\n64\r\nonly a pa";

static void answers(Client *c, int is_head, int status, const char *body, size_t size, long says, const char *to) {
  char head[2048];
  int n = snprintf(head, sizeof head, "HTTP/1.1 %d It\r\nContent-Length: %ld\r\nX-Twice: one\r\nX-Twice: two\r\n%s%s%s\r\n", status,
                   says < 0 ? (long)size : says, to ? "Location: " : "", to ? to : "", to ? "\r\n" : "");
  puts_all(c, head, (size_t)n);
  if (!is_head) puts_all(c, body, size);
}

/* One request. 0: there's no other. */
static int serves(Client *c) {
  char *all = malloc(MOST + 1), *end = 0;
  int size = 0, more = 0;
  while (!end && size < MOST) {
    int n = gets(c, all + size, MOST - size);
    if (n <= 0) goto over;
    size += n, all[size] = 0, end = strstr(all, "\r\n\r\n");
  }
  if (!end) goto over;
  *end = 0;
  char *body = end + 4, *line = strstr(all, "\r\n"), *method = all, *path = strchr(all, ' ');
  if (line) *line = 0, line += 2;
  if (!path) goto over;
  *path++ = 0;
  char *protocol = strchr(path, ' ');
  if (protocol) *protocol = 0;
  if (!strcmp(path, "/gone")) { /* while it's still being asked */
    setsockopt(c->fd, SOL_SOCKET, SO_LINGER, &(struct linger){1, 0}, sizeof(struct linger));
    goto over;
  }
  char *told = 0;
  size_t told_size = 0;
  long expected = 0;
  FILE *out = open_memstream(&told, &told_size);
  fputs("{\"headers\": {", out);
  for (int first = 1; line && *line; first = 0) {
    char *next = strstr(line, "\r\n"), *value = strchr(line, ':');
    if (next) *next = 0, next += 2;
    if (value) {
      *value++ = 0;
      while (*value == ' ') value++;
      if (!strcasecmp(line, "content-length")) expected = atol(value);
      for (char *p = line; *p; p++) if (*p >= 'A' && *p <= 'Z') *p = (char)(*p + 32);
      if (!first) fputs(", ", out);
      quoted(out, line, strlen(line)), fputs(": ", out), quoted(out, value, strlen(value));
    }
    line = next;
  }
  long there = size - (body - all);
  while (there < expected && size < MOST) {
    int n = gets(c, all + size, MOST - size);
    if (n <= 0) break;
    size += n, there += n;
  }
  fputs("}, \"method\": ", out), quoted(out, method, strlen(method)), fputs(", \"path\": ", out), quoted(out, path, strlen(path));
  fputs(", \"body\": ", out), quoted(out, body, (size_t)there), fputc('}', out), fclose(out);
  int is_head = !strcmp(method, "HEAD");
  more = 1;
  if (!strncmp(path, "/to?", 4)) answers(c, is_head, 302, "over there", 10, -1, path + 4);
  else if (!strcmp(path, "/around")) answers(c, is_head, 302, "over there", 10, -1, path);
  else if (!strcmp(path, "/half")) answers(c, is_head, 200, "only a pa", 9, 100, 0), more = 0;
  else if (!strcmp(path, "/chunk")) puts_all(c, CHUNK, sizeof CHUNK - 1), more = 0;
  else if (!strcmp(path, "/slow")) sleep(60);
  else if (!strncmp(path, "/status/", 8)) answers(c, is_head, atoi(path + 8), "a page", 6, -1, 0);
  else answers(c, is_head, 200, told, told_size, -1, 0);
  free(told);
over:
  free(all);
  return more;
}

static void *talks(void *given) {
  Client *c = given;
  if (!c->ssl || SSL_accept(c->ssl) == 1) while (serves(c)) {}
  if (c->ssl) SSL_free(c->ssl); // without saying goodbye, so that half an answer is one
  close(c->fd), free(c);
  return 0;
}

static void *listens(void *given) {
  Server *s = given;
  sigset_t pipe; /* whoever asks can be gone before the answer is written, here and in the threads of this one */
  sigemptyset(&pipe), sigaddset(&pipe, SIGPIPE), pthread_sigmask(SIG_BLOCK, &pipe, 0);
  for (;;) {
    int fd = accept(s->fd, 0, 0);
    if (fd < 0) continue;
    Client *c = calloc(1, sizeof *c);
    c->fd = fd;
    if (s->context) c->ssl = SSL_new(s->context), SSL_set_fd(c->ssl, fd);
    pthread_t thread;
    if (!pthread_create(&thread, 0, talks, c)) pthread_detach(thread);
  }
  return 0;
}

/* Its port. `file` has the certificate and its key, or is empty for one without encryption. 0: it couldn't start. */
int32_t tests_https(const char *file) {
  Server *s = calloc(1, sizeof *s);
  signal(SIGPIPE, SIG_DFL); /* as in the product, also when whoever started the tests ignores it */
  if (*file) {
    s->context = SSL_CTX_new(TLS_server_method());
    if (SSL_CTX_use_certificate_chain_file(s->context, file) != 1 || SSL_CTX_use_PrivateKey_file(s->context, file, SSL_FILETYPE_PEM) != 1) return 0;
  }
  struct sockaddr_in at = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
  socklen_t size = sizeof at;
  s->fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
  pthread_t thread;
  if (s->fd < 0 || bind(s->fd, (struct sockaddr *)&at, size) || listen(s->fd, 16) || getsockname(s->fd, (struct sockaddr *)&at, &size)) return 0;
  if (pthread_create(&thread, 0, listens, s)) return 0;
  pthread_detach(thread);
  return ntohs(at.sin_port);
}
