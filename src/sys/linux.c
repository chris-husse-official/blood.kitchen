/* What Linux does for processes.blood, locks.blood and files.blood. A result below 0 is an error, whose number is in errno. */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <pthread.h>
#include <pty.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/eventfd.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

/* ---- processes ---- */

/* The texts of a block, each of which ends with a zero byte. The list ends with a null, and is freed as a whole. */
static char **texts_of(const uint8_t *block, size_t size) {
  size_t count = 0;
  for (size_t i = 0; i < size; i++) count += block[i] == 0;
  char **all = malloc((count + 1) * sizeof *all + size);
  if (!all) return 0;
  char *copy = (char *)(all + count + 1);
  if (size) memcpy(copy, block, size);
  for (size_t i = 0; i < count; i++) {
    all[i] = copy;
    copy += strlen(copy) + 1;
  }
  all[count] = 0;
  return all;
}

struct child {
  char *const *words, *const *variables, *const *places; /* where the program can be */
  const char *folder;
  const int32_t *keeps;
  size_t kept;
  int from[3];
  int32_t alone; /* 1: in a group of its own, 2: in a session of its own */
  volatile int wrong, at_folder;
};

/* In the new process, which still shares the memory of the old one. So nothing here may change that but `wrong`. */
static void become(struct child *c) {
  struct sigaction usual = {.sa_handler = SIG_DFL}, now;
  for (int number = 1; number < _NSIG; number++) {
    if (number == SIGKILL || number == SIGSTOP || sigaction(number, 0, &now) != 0) continue;
    bool ignored = !(now.sa_flags & SA_SIGINFO) && now.sa_handler == SIG_IGN;
    if (!ignored || number == SIGPIPE || number == SIGXFSZ) sigaction(number, &usual, 0);
  }
  if (c->alone == 1 && setpgid(0, 0) != 0) goto failed;
  if (c->alone == 2 && setsid() < 0) goto failed;
  if (c->folder[0] && chdir(c->folder) != 0) {
    c->at_folder = 1;
    goto failed;
  }
  for (int i = 0; i < 3; i++)
    if (dup2(c->from[i], i) < 0) goto failed;
  /* nothing else is open there but what it's given: no lock and no pipe of another one */
  if (syscall(SYS_close_range, 3u, ~0u, 4u /* CLOSE_RANGE_CLOEXEC */) != 0) {
    long most = sysconf(_SC_OPEN_MAX);
    for (int fd = 3; fd < most; fd++) fcntl(fd, F_SETFD, FD_CLOEXEC);
  }
  for (size_t i = 0; i < c->kept; i++)
    if (fcntl(c->keeps[i], F_SETFD, 0) != 0) goto failed;
  sigset_t none; /* what this program blocks to hear it in its own time, such as SIGTERM, would never reach the new one */
  sigemptyset(&none);
  sigprocmask(SIG_SETMASK, &none, 0);
  int why = ENOENT;
  for (char *const *place = c->places; *place; place++) {
    execve(*place, c->words, c->variables);
    if (errno == EACCES) why = EACCES;
    else if (errno != ENOENT && errno != ENOTDIR) goto failed;
  }
  errno = why;
failed:
  c->wrong = errno;
  _exit(127);
}

/* Its number. An error above 100000: the folder is what's wrong, with the error that is left without these. */
int32_t sys_start(const uint8_t *words, size_t words_size, const uint8_t *variables, size_t variables_size,
                  const uint8_t *places, size_t places_size, const char *folder, int32_t in, int32_t out, int32_t err,
                  const int32_t *keeps, size_t kept, int32_t alone) {
  struct child c = {.folder = folder, .keeps = keeps, .kept = kept, .alone = alone, .from = {-1, -1, -1}};
  char **w = texts_of(words, words_size), **v = texts_of(variables, variables_size), **p = texts_of(places, places_size);
  const int32_t given[3] = {in, out, err};
  int pid = -1, why = 0;
  if (!w || !v || !p) why = ENOMEM;
  /* above the first three, so that none is overwritten before it's used */
  for (int i = 0; i < 3 && !why; i++) {
    int fd = given[i] >= 0 ? given[i] : open("/dev/null", (i ? O_WRONLY : O_RDONLY) | O_CLOEXEC);
    c.from[i] = fd < 0 ? -1 : fcntl(fd, F_DUPFD_CLOEXEC, 3);
    if (c.from[i] < 0) why = errno;
    if (given[i] < 0 && fd >= 0) close(fd);
  }
  if (!why) {
    sigset_t all, before;
    sigfillset(&all);
    c.words = w, c.variables = v, c.places = p;
    pthread_sigmask(SIG_SETMASK, &all, &before);
    pid = vfork();
    if (pid == 0) become(&c);
    if (pid < 0) why = errno;
    pthread_sigmask(SIG_SETMASK, &before, 0);
  }
  if (pid > 0 && c.wrong) {
    why = c.wrong + (c.at_folder ? 100000 : 0);
    while (waitpid(pid, 0, 0) < 0 && errno == EINTR) {}
  }
  for (int i = 0; i < 3; i++)
    if (c.from[i] >= 0) close(c.from[i]);
  free(w), free(v), free(p);
  if (why) {
    errno = why;
    return -1;
  }
  return pid;
}

/* A file that can be read once this process of ours has ended. */
int32_t sys_end_of(int32_t pid) { return (int32_t)syscall(SYS_pidfd_open, pid, 0); }

/* 0: it still runs. 1: it has ended, with this code, or below 0 by this signal. */
int32_t sys_ended(int32_t pid, bool wait, int32_t *code) {
  int status = 0, found;
  do found = waitpid(pid, &status, wait ? 0 : WNOHANG);
  while (found < 0 && errno == EINTR);
  if (found <= 0) return found;
  *code = WIFEXITED(status) ? WEXITSTATUS(status) : -WTERMSIG(status);
  return 1;
}

/* To all that a process has started with it. Nobody there any more is no error. */
int32_t sys_signal_group(int32_t pid, int32_t number) { return kill(-pid, number) == 0 || errno == ESRCH ? 0 : -1; }

int32_t sys_signal_one(int32_t pid, int32_t number) { return kill(pid, number) == 0 || errno == ESRCH ? 0 : -1; }

/* ---- pipes ---- */

int32_t sys_pipe(int32_t *reads, int32_t *writes) {
  int both[2];
  if (pipe2(both, O_CLOEXEC) != 0) return -1;
  *reads = both[0], *writes = both[1];
  return 0;
}
int32_t sys_never_waits(int32_t fd) {
  int flags = fcntl(fd, F_GETFL);
  return flags < 0 ? -1 : fcntl(fd, F_SETFL, flags | O_NONBLOCK);
}
int64_t sys_read(int32_t fd, uint8_t *out, size_t room) {
  ssize_t got;
  do got = read(fd, out, room);
  while (got < 0 && errno == EINTR);
  return got;
}
/* A reader that is gone is an error like others, and no signal that ends the program. */
int64_t sys_write(int32_t fd, const uint8_t *from, size_t size) {
  sigset_t pipe, before, waiting;
  sigemptyset(&pipe), sigaddset(&pipe, SIGPIPE);
  pthread_sigmask(SIG_BLOCK, &pipe, &before);
  sigpending(&waiting);
  bool was = sigismember(&waiting, SIGPIPE);
  ssize_t wrote;
  do wrote = write(fd, from, size);
  while (wrote < 0 && errno == EINTR);
  int why = errno;
  if (wrote < 0 && why == EPIPE && !was) sigtimedwait(&pipe, 0, &(struct timespec){0, 0});
  pthread_sigmask(SIG_SETMASK, &before, 0);
  errno = why;
  return wrote;
}
void sys_close(int32_t fd) {
  if (fd >= 0) close(fd);
}
/* Waits until one of these can go on. Those below 0 are left out. `ms` below 0: as long as it takes. */
int32_t sys_wait(const int32_t *reads, size_t reading, int32_t writes, int64_t ms, uint32_t *ready) {
  struct pollfd all[32];
  *ready = 0;
  if (reading >= 31) return errno = EINVAL, -1;
  for (size_t i = 0; i < reading; i++) all[i] = (struct pollfd){.fd = reads[i], .events = POLLIN};
  all[reading] = (struct pollfd){.fd = writes, .events = POLLOUT};
  int found = poll(all, reading + 1, ms < 0 ? -1 : ms > INT_MAX ? INT_MAX : (int)ms);
  if (found < 0) return errno == EINTR ? 0 : -1;
  for (size_t i = 0; i <= reading; i++)
    if (all[i].fd >= 0 && all[i].revents) *ready |= 1u << i;
  return found;
}

/* The same end of a pipe, with a number of its own. */
int32_t sys_another(int32_t fd) { return fcntl(fd, F_DUPFD_CLOEXEC, 3); }

/* ---- between the threads of the program ---- */

int32_t sys_flag(void) { return eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK); }
void sys_raise(int32_t flag) {
  uint64_t one = 1;
  while (write(flag, &one, sizeof one) < 0 && errno == EINTR) {}
}

/* The first Ctrl-C raises the flag, and the next one ends this program. Below 0: the first one ends it. */
static volatile sig_atomic_t ctrl_c_flag = -1;
static void on_ctrl_c(int number) {
  int before = errno;
  int32_t flag = ctrl_c_flag;
  (void)number;
  if (flag < 0) _exit(130);
  ctrl_c_flag = -1;
  sys_raise(flag);
  errno = before;
}
void sys_ctrl_c(int32_t flag) {
  struct sigaction how;
  memset(&how, 0, sizeof how);
  ctrl_c_flag = flag;
  how.sa_handler = on_ctrl_c;
  how.sa_flags = SA_RESTART;
  sigemptyset(&how.sa_mask);
  sigaction(SIGINT, &how, NULL);
}

/* A thread that has it can take it again. */
uint64_t sys_turn(void) {
  pthread_mutex_t *turn = malloc(sizeof *turn);
  pthread_mutexattr_t kind;
  if (!turn) abort();
  pthread_mutexattr_init(&kind);
  pthread_mutexattr_settype(&kind, PTHREAD_MUTEX_RECURSIVE);
  pthread_mutex_init(turn, &kind);
  pthread_mutexattr_destroy(&kind);
  return (uint64_t)(uintptr_t)turn;
}
bool sys_turn_try(uint64_t turn) { return pthread_mutex_trylock((pthread_mutex_t *)(uintptr_t)turn) == 0; }
void sys_turn_give(uint64_t turn) { pthread_mutex_unlock((pthread_mutex_t *)(uintptr_t)turn); }
/* One for the whole program, by its number. */
uint64_t sys_turn_of_all(uint32_t number) {
  static pthread_mutex_t first = PTHREAD_MUTEX_INITIALIZER;
  static uint64_t all[16];
  if (number >= 16) abort();
  pthread_mutex_lock(&first);
  if (!all[number]) all[number] = sys_turn();
  uint64_t found = all[number];
  pthread_mutex_unlock(&first);
  return found;
}

/* All variables of a process, as many as there is room for. Below 0: it has ended, or it's somebody else's. */
int64_t sys_variables_of(int32_t pid, uint8_t *out, size_t room) {
  char file[40];
  snprintf(file, sizeof file, "/proc/%d/environ", pid);
  int fd = open(file, O_RDONLY | O_CLOEXEC);
  if (fd < 0) return -1;
  size_t size = 0;
  int64_t got = 1;
  while (got > 0 && size < room) {
    got = sys_read(fd, out + size, room - size);
    if (got > 0) size += (size_t)got;
  }
  close(fd);
  return got < 0 ? -1 : (int64_t)size;
}

/* ---- files ---- */

/* Only what is there itself: no link is followed, and a pipe doesn't make anybody wait. */
int32_t sys_open_only(const char *path, bool folder) {
  int fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | (folder ? O_DIRECTORY : O_NONBLOCK));
  if (fd < 0 || folder) return fd;
  struct stat its;
  if (fstat(fd, &its) == 0 && S_ISREG(its.st_mode)) return fd;
  close(fd);
  return errno = EINVAL, -1;
}

/* A path as C wants it. Blood could make one too, but that takes longer than to look at the file. */
static const char *path_of(const uint8_t *path, size_t size, char out[PATH_MAX]) {
  if (size >= PATH_MAX) return errno = ENAMETOOLONG, NULL;
  if (memchr(path, 0, size)) return errno = EINVAL, NULL;
  memcpy(out, path, size);
  out[size] = 0;
  return out;
}

/* The kind of what is there, and no link is followed. 0: nothing, 1: a file, 2: a folder, 3: a link, 4: something else. */
int32_t sys_kind(const uint8_t *name, size_t size, uint32_t *mode) {
  char room[PATH_MAX];
  const char *path = path_of(name, size, room);
  struct stat there;
  *mode = 0;
  if (!path || lstat(path, &there) != 0) return errno == ENOENT || errno == ENOTDIR ? 0 : -1;
  *mode = there.st_mode & 07777;
  if (S_ISREG(there.st_mode)) return 1;
  if (S_ISDIR(there.st_mode)) return 2;
  return S_ISLNK(there.st_mode) ? 3 : 4;
}
/* The same for what a link leads to. */
int32_t sys_real_kind(const uint8_t *name, size_t size, uint32_t *mode) {
  char room[PATH_MAX];
  const char *path = path_of(name, size, room);
  struct stat there;
  if (!path || stat(path, &there) != 0) return 0;
  *mode = there.st_mode & 07777;
  return S_ISREG(there.st_mode) ? 1 : S_ISDIR(there.st_mode) ? 2 : 4;
}
/* The group of what is there, also behind a link, or -1. */
int64_t sys_group(const char *path) {
  struct stat there;
  return stat(path, &there) != 0 ? -1 : (int64_t)there.st_gid;
}
/* Whether this user may read or write what is there, also behind a link. It isn't opened, since that alone can do something
   to a device. */
bool sys_may_open(const char *path) {
  return faccessat(AT_FDCWD, path, R_OK, AT_EACCESS) == 0 || faccessat(AT_FDCWD, path, W_OK, AT_EACCESS) == 0;
}
int32_t sys_chmod(const char *path, uint32_t mode) { return chmod(path, mode); }
int64_t sys_read_link(const char *path, uint8_t *out, size_t room) { return readlink(path, (char *)out, room); }
int32_t sys_link_to(const char *target, const char *path) { return symlink(target, path); }
int32_t sys_unlink(const char *path) { return unlink(path); }
int32_t sys_remove_folder(const char *path) { return rmdir(path); }
int32_t sys_rename(const char *from, const char *to) { return rename(from, to); }
/* A new file for one's own writing. It's an error when anything is there, also a link. */
int32_t sys_new_file(const char *path, uint32_t mode) {
  return open(path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, mode);
}
int32_t sys_set_mode(int32_t fd, uint32_t mode) { return fchmod(fd, mode); }
int32_t sys_sync(int32_t fd) { return fsync(fd); }

/* What is in this folder goes, and nothing behind a link. Some tools make their folders read-only. */
static int empty(int fd) {
  if (fchmod(fd, 0700) != 0) return close(fd), -1;
  DIR *folder = fdopendir(fd);
  if (!folder) return close(fd), -1;
  int why = 0;
  struct dirent *one;
  while (!why && (errno = 0, one = readdir(folder))) {
    if (!strcmp(one->d_name, ".") || !strcmp(one->d_name, "..")) continue;
    if (unlinkat(fd, one->d_name, 0) == 0 || errno == ENOENT) continue;
    if (errno != EISDIR && errno != EPERM) { why = errno; break; }
    int inside = openat(fd, one->d_name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (inside < 0 && errno == EACCES && fchmodat(fd, one->d_name, 0700, 0) == 0)
      inside = openat(fd, one->d_name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (inside < 0 || empty(inside) != 0 || unlinkat(fd, one->d_name, AT_REMOVEDIR) != 0) why = errno;
  }
  if (!why) why = errno;
  closedir(folder);
  errno = why;
  return why ? -1 : 0;
}
int32_t sys_remove_all(const char *path) {
  int fd = open(path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  if (fd < 0 && errno == EACCES && chmod(path, 0700) == 0) fd = open(path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  if (fd < 0) return -1;
  return empty(fd) == 0 ? rmdir(path) : -1;
}

/* All that is under a folder and has this name, or everything when that is empty: the folder that it's in, and the size
   of what it is. Each one is its path from there and a zero byte. Nothing is followed, and nothing inside of a folder with
   the name is looked at. What disappears meanwhile, or can't be read, is left out. */
struct list { uint8_t *all; size_t size, room; uint64_t bytes; };
static bool put(struct list *l, const char *path, size_t size) {
  if (l->size + size + 1 > l->room) {
    size_t room = (l->room + size + 1) * 2;
    uint8_t *more = realloc(l->all, room);
    if (!more) return false;
    l->all = more, l->room = room;
  }
  memcpy(l->all + l->size, path, size);
  l->all[l->size + size] = 0;
  l->size += size + 1;
  return true;
}
static void look(int fd, char *path, size_t used, const char *name, struct list *found) {
  DIR *folder = fdopendir(fd);
  struct dirent *one;
  if (!folder) { close(fd); return; }
  while ((one = readdir(folder))) {
    if (!strcmp(one->d_name, ".") || !strcmp(one->d_name, "..")) continue;
    size_t size = strlen(one->d_name);
    struct stat there;
    if (name[0] && !strcmp(one->d_name, name)) { put(found, path, used ? used - 1 : 0); continue; }
    bool is_folder = one->d_type == DT_DIR;
    if (!name[0] || one->d_type == DT_UNKNOWN) {
      if (fstatat(fd, one->d_name, &there, AT_SYMLINK_NOFOLLOW) != 0) continue;
      is_folder = S_ISDIR(there.st_mode);
      if (!name[0] && !is_folder) found->bytes += (uint64_t)there.st_size;
    }
    if (used + size + 2 > PATH_MAX * 4) continue;
    memcpy(path + used, one->d_name, size);
    if (!name[0]) put(found, path, used + size);
    if (!is_folder) continue;
    int inside = openat(fd, one->d_name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (inside < 0) continue;
    path[used + size] = '/';
    look(inside, path, used + size + 1, name, found);
  }
  closedir(folder);
}
uint64_t sys_look(const char *folder, const char *name) {
  struct list *found = calloc(1, sizeof *found);
  char *path = malloc(PATH_MAX * 4);
  if (!found || !path) abort();
  int fd = open(folder, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  if (fd >= 0) look(fd, path, 0, name, found);
  free(path);
  return (uint64_t)(uintptr_t)found;
}
uint64_t sys_look_bytes(uint64_t found) { return ((struct list *)(uintptr_t)found)->bytes; }
uint64_t sys_look_size(uint64_t found) { return ((struct list *)(uintptr_t)found)->size; }
void sys_look_end(uint64_t number, uint8_t *out, size_t size) {
  struct list *found = (struct list *)(uintptr_t)number;
  if (size) memcpy(out, found->all, size < found->size ? size : found->size);
  free(found->all);
  free(found);
}

/* ---- what a program that breaks says last ---- */

/* The project that this thread works for, and the file that its name goes into when the program ends because of it. */
static _Thread_local char works_for[256];
static char broke_file[4096];
static pid_t owner;
static void says_last(void) {
  int file = broke_file[0] ? open(broke_file, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600) : -1;
  if (file < 0) return;
  (void)!write(file, works_for, strlen(works_for));
  close(file);
}
void sys_works_for(const char *project) { snprintf(works_for, sizeof works_for, "%s", project); }
void sys_says_last(const char *file) {
  snprintf(broke_file, sizeof broke_file, "%s", file);
  owner = getpid();
}
/* A trap ends the program with this one, in the thread that broke: here in place of the C library's. */
_Noreturn void _exit(int code) {
  if (owner && getpid() == owner && code != 0 && code != 130) says_last();
  _Exit(code);
}

/* Without waiting for its threads. */
void sys_ends(int32_t code) { _exit(code); }

/* ---- the terminal ---- */

bool sys_is_terminal(int32_t fd) { return isatty(fd) == 1; }
/* How many signs a line has there, or 0. */
int32_t sys_columns(int32_t fd) {
  struct winsize size;
  return ioctl(fd, TIOCGWINSZ, &size) == 0 ? size.ws_col : 0;
}

/* A terminal that nobody sees: what a program in it reads and writes comes and goes at `ours`. */
int32_t sys_terminal(uint16_t rows, uint16_t columns, int32_t *ours, int32_t *its) {
  struct winsize size = {.ws_row = rows, .ws_col = columns};
  int one, other;
  if (openpty(&one, &other, 0, 0, &size) != 0) return -1;
  fcntl(one, F_SETFD, FD_CLOEXEC), fcntl(other, F_SETFD, FD_CLOEXEC);
  *ours = one, *its = other;
  return 0;
}

/* ---- the clock ---- */

/* By how many seconds a clock here is ahead of UTC at this moment. 0 when nobody knows. */
int64_t sys_ahead_of_utc(int64_t seconds) {
  time_t at = (time_t)seconds;
  struct tm here;
  return localtime_r(&at, &here) ? (int64_t)here.tm_gmtoff : 0;
}
