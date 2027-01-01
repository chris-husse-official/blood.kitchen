/* What a job in a container could try. A result below 0 is an error, whose number is in errno. */
#define _GNU_SOURCE
#include <errno.h>
#include <stdint.h>
#include <string.h>
#include <sys/ipc.h>
#include <sys/msg.h>
#include <sys/sem.h>
#include <sys/shm.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

/* One of each kind that System V has. */
int32_t scripted_share(void) {
  if (shmget(0, 4096, IPC_CREAT | 0600) < 0 || semget(0, 1, IPC_CREAT | 0600) < 0) return -1;
  return msgget(0, IPC_CREAT | 0600) < 0 ? -1 : 0;
}

/* The path can only be short. */
int32_t scripted_connect(const char *path) {
  struct sockaddr_un to = {.sun_family = AF_UNIX};
  if (strlen(path) >= sizeof to.sun_path) return errno = ENAMETOOLONG, -1;
  strcpy(to.sun_path, path);
  int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
  if (fd < 0) return -1;
  if (connect(fd, (struct sockaddr *)&to, sizeof to) == 0) return fd;
  int why = errno;
  return close(fd), errno = why, -1;
}

/* Whether Docker answers at this socket. */
int32_t scripted_ping(const char *path) {
  static const char asks[] = "GET /_ping HTTP/1.0\r\n\r\n";
  int fd = scripted_connect(path);
  if (fd < 0) return -1;
  char said[1000] = "";
  int bad = write(fd, asks, sizeof asks - 1) < 0 || read(fd, said, sizeof said - 1) < 0, why = errno;
  close(fd);
  if (bad) return errno = why, -1;
  return strstr(said, "200 OK") ? 0 : (errno = EPROTO, -1);
}
