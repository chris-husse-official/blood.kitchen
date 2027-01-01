/* What Linux does for the program inside the containers. A result below 0 is an error, whose number is in errno. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ipc.h>
#include <sys/msg.h>
#include <sys/sem.h>
#include <sys/shm.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

/* The first process of a container that stays. It only waits, and collects what has ended, until it's killed. A process
   whose parent is gone becomes a child of this one, and would stay in the list of processes after its end. */
void inside_live(void) {
  sigset_t child;
  sigemptyset(&child), sigaddset(&child, SIGCHLD);
  sigprocmask(SIG_BLOCK, &child, 0); /* so that none is missed between two waits */
  for (;;) {
    while (waitpid(-1, 0, WNOHANG) > 0) {}
    sigwaitinfo(&child, 0);
  }
}

/* A socket's own path can only be short, so it's named through its folder. */
static int address(const char *path, struct sockaddr_un *to) {
  char folder[4096];
  const char *slash = strrchr(path, '/');
  size_t size = slash ? (size_t)(slash - path) : 0;
  if (!slash || size >= sizeof folder) return errno = ENAMETOOLONG, -1;
  memcpy(folder, path, size), folder[size] = 0;
  int fd = open(size ? folder : "/", O_PATH | O_DIRECTORY | O_CLOEXEC);
  if (fd < 0) return -1;
  *to = (struct sockaddr_un){.sun_family = AF_UNIX};
  if (snprintf(to->sun_path, sizeof to->sun_path, "/proc/self/fd/%d/%s", fd, slash + 1) >= (int)sizeof to->sun_path)
    return close(fd), errno = ENAMETOOLONG, -1;
  return fd;
}
static int32_t opened(const char *path, int listens) {
  struct sockaddr_un to;
  int folder = address(path, &to);
  if (folder < 0) return -1;
  int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | (listens ? SOCK_NONBLOCK : 0), 0);
  int bad = fd < 0;
  if (!bad && listens) {
    unlink(to.sun_path);
    bad = bind(fd, (struct sockaddr *)&to, sizeof to) != 0 || listen(fd, 64) != 0;
  } else if (!bad) bad = connect(fd, (struct sockaddr *)&to, sizeof to) != 0;
  int why = errno;
  close(folder);
  if (bad && fd >= 0) close(fd);
  errno = why;
  return bad ? -1 : fd;
}
int32_t inside_listen(const char *path) { return opened(path, 1); }
int32_t inside_connect(const char *path) { return opened(path, 0); }
int32_t inside_accept(int32_t fd) { return accept4(fd, 0, 0, SOCK_CLOEXEC | SOCK_NONBLOCK); }

/* What System V has: 0 is shared memory, 1 semaphores and 2 message queues. */
int32_t inside_remove_shared(int32_t kind, int32_t number) {
  if (kind == 0) return shmctl(number, IPC_RMID, 0);
  if (kind == 1) return semctl(number, 0, IPC_RMID);
  return msgctl(number, IPC_RMID, 0);
}
