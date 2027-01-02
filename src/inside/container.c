/* What Linux does for the program inside the containers. A result below 0 is an error, whose number is in errno. */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <linux/openat2.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ipc.h>
#include <sys/mount.h>
#include <sys/msg.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/sem.h>
#include <sys/shm.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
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

/* ---- a container with Docker in it: nest.blood ---- */

/* Into a file of the kernel, which takes a text only at once. */
int32_t inside_write(const char *path, const char *text) {
  int fd = open(path, O_WRONLY | O_CLOEXEC);
  if (fd < 0) return -1;
  ssize_t size = (ssize_t)strlen(text), wrote = write(fd, text, (size_t)size);
  int why = errno;
  close(fd);
  errno = why;
  return wrote == size ? 0 : -1;
}

static int maps(int pid, const char *name, const char *text) {
  char path[64];
  snprintf(path, sizeof path, "/proc/%d/%s", pid, name);
  return inside_write(path, text);
}

/* Goes on twice, as `fork` does. In the new process the result is 0: it has its own users, mounts, network and shared
   memory. For the other one it's the number of the new process. Each map is the text for /proc/<pid>/uid_map, which only
   the one outside may write. */
int32_t inside_apart(const char *users, const char *groups) {
  int says[2], hears[2], why = 0;
  if (pipe2(says, O_CLOEXEC) != 0) return -1;
  if (pipe2(hears, O_CLOEXEC) != 0) return why = errno, close(says[0]), close(says[1]), errno = why, -1;
  int pid = fork();
  if (pid == 0) {
    char go;
    close(says[0]), close(hears[1]);
    if (unshare(CLONE_NEWUSER | CLONE_NEWNS | CLONE_NEWNET | CLONE_NEWIPC) != 0) why = errno;
    if (write(says[1], &why, sizeof why) != sizeof why || why || read(hears[0], &go, 1) != 1) _exit(1);
    close(says[1]), close(hears[0]);
    return 0;
  }
  if (pid < 0) why = errno;
  close(says[1]), close(hears[0]);
  if (!why && read(says[0], &why, sizeof why) != sizeof why) why = ECHILD;
  if (!why) {
    if (maps(pid, "uid_map", users) != 0 || maps(pid, "gid_map", groups) != 0) why = errno;
    else if (write(hears[1], "", 1) != 1) why = errno;
  }
  close(says[0]), close(hears[1]);
  if (!why) return pid;
  if (pid > 0) waitpid(pid, 0, 0);
  return errno = why, -1;
}

/* The new process becomes the root in there, and can never get more rights. The network has to be ready before: from then on
   nobody outside can open what belongs to this process in /proc. */
int32_t inside_root(void) {
  if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0 || setgroups(0, 0) != 0 || setresgid(0, 0, 0) != 0) return -1;
  return setresuid(0, 0, 0);
}

/* Collects whatever ends, as the first process of a container has to, until this one has. Its exit code. */
int32_t inside_collect(int32_t pid) {
  for (;;) {
    int status, ended = waitpid(-1, &status, 0);
    if (ended < 0 && errno != EINTR) return -1;
    if (ended == pid) return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
  }
}

int32_t inside_give(const char *path, uint32_t user, uint32_t group) {
  return fchownat(AT_FDCWD, path, user, group, AT_SYMLINK_NOFOLLOW);
}
int32_t inside_mount(const char *what, const char *place, const char *kind, const char *how) {
  return mount(what, place, *kind ? kind : 0, *kind ? 0 : MS_BIND, *how ? how : 0);
}
/* Only the first process of new ones may mount their /proc, so another one tries it. */
int32_t inside_try_proc(const char *place) {
  int pid = fork(), status;
  if (pid == 0) {
    if (unshare(CLONE_NEWPID) != 0) _exit(errno);
    int first = fork();
    if (first == 0) _exit(mount("proc", place, "proc", MS_NOSUID | MS_NODEV | MS_NOEXEC, 0) ? errno : 0);
    if (first < 0 || waitpid(first, &status, 0) < 0) _exit(errno);
    _exit(WIFEXITED(status) ? WEXITSTATUS(status) : EINTR);
  }
  if (pid < 0 || waitpid(pid, &status, 0) < 0) return -1;
  errno = WIFEXITED(status) ? WEXITSTATUS(status) : EINTR;
  return errno ? -1 : 0;
}
/* Only root may open this device from now on, and nobody inside is that. What is mounted over it isn't enough: a nested
   container can have the right to take it away. When the device itself is mounted from elsewhere, it stays as it is. */
int32_t inside_shut(const char *device) {
  struct stat its, around;
  if (stat("/dev", &around) != 0 || lstat(device, &its) != 0) return -1;
  return S_ISCHR(its.st_mode) && its.st_dev == around.st_dev ? chmod(device, 0600) : 0;
}
int32_t inside_try_open(const char *path) {
  int fd = open(path, O_RDWR | O_CLOEXEC);
  return fd < 0 ? -1 : close(fd);
}

/* Becomes this user, who has no rights of root any more, and then this program. It only comes back with an error. */
int32_t inside_become(uint32_t user, uint32_t group, const uint32_t *groups, size_t count, const uint8_t *words,
                      size_t size) {
  char *all[4096];
  size_t many = 0;
  for (size_t at = 0; at < size; at += strlen((const char *)words + at) + 1) {
    if (many == sizeof all / sizeof *all - 1) return errno = E2BIG, -1;
    all[many++] = (char *)words + at;
  }
  all[many] = 0;
  if (!many || !user) return errno = EINVAL, -1;
  if (setgroups(count, groups) != 0 || setresgid(group, group, group) != 0 || setresuid(user, user, user) != 0) return -1;
  execvp(all[0], all);
  return -1;
}

/* ---- files that go back to the user: own.blood ---- */

/* One thing in an open folder. It's another mount, or a link on the way: an error. A link itself can be opened, and what
   it leads to isn't touched. */
static int thing(int folder, const char *name, int flags) {
  struct open_how how = {.flags = (uint64_t)(flags | O_NOFOLLOW | O_CLOEXEC),
                         .resolve = RESOLVE_NO_XDEV | RESOLVE_NO_SYMLINKS | RESOLVE_BENEATH};
  return (int)syscall(SYS_openat2, folder, name, &how, sizeof how);
}
/* How many things couldn't be given. The folder is open, and is closed here. `why` is the last error. */
static int32_t gives(int folder, uint32_t user, uint32_t group, int *why) {
  int32_t failed = 0;
  DIR *all = fdopendir(folder);
  if (!all) return *why = errno, close(folder), 1;
  for (;;) {
    errno = 0;
    struct dirent *one = readdir(all);
    if (!one) {
      if (errno) *why = errno, failed++;
      break;
    }
    if (!strcmp(one->d_name, ".") || !strcmp(one->d_name, "..")) continue;
    int fd = thing(folder, one->d_name, O_PATH);
    if (fd < 0) {
      if (errno != EXDEV && errno != ENOENT) *why = errno, failed++; /* a mount, or it's gone */
      continue;
    }
    struct stat its;
    int bad = fstat(fd, &its) != 0;
    if (!bad && its.st_uid != user) bad = fchownat(fd, "", user, group, AT_EMPTY_PATH | AT_SYMLINK_NOFOLLOW) != 0;
    if (bad) *why = errno, failed++;
    else if (S_ISDIR(its.st_mode)) {
      int inner = thing(fd, ".", O_RDONLY | O_DIRECTORY);
      if (inner < 0) *why = errno, failed++;
      else failed += gives(inner, user, group, why);
    }
    close(fd);
  }
  closedir(all);
  return failed;
}
int32_t inside_own(const char *path, uint32_t user, uint32_t group) {
  /* `gives` has two files open for each level of folders. Without more of them it goes as deep as it can */
  struct rlimit files;
  if (getrlimit(RLIMIT_NOFILE, &files) == 0) files.rlim_cur = files.rlim_max, setrlimit(RLIMIT_NOFILE, &files);
  /* on the way to the folder there are mounts, but no links either */
  struct open_how how = {.flags = O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC, .resolve = RESOLVE_NO_SYMLINKS};
  int folder = (int)syscall(SYS_openat2, AT_FDCWD, path, &how, sizeof how), why = 0;
  if (folder < 0) return -1;
  struct stat its;
  if (fstat(folder, &its) != 0 || (its.st_uid != user && fchown(folder, user, group) != 0)) return why = errno, close(folder), errno = why, -1;
  int32_t failed = gives(folder, user, group, &why);
  return errno = why, failed ? -1 : 0;
}
