/* `just check` runs only tests that start no program and open no connection. In a quick run (SWARM_TEST_QUICK) the kernel
   refuses both, whichever way a test tries, and ends the test with a line that says so. */
#include <errno.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <signal.h>
#include <stddef.h>
#include <stdlib.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <unistd.h>

static void refused(int signal) {
  static const char why[] = "a quick test starts no program and opens no connection: give it @tag(\"slow\")\n";
  (void)signal;
  (void)!write(2, why, sizeof why - 1);
  _exit(97);
}

__attribute__((constructor)) static void only_quick(void) {
  if (!getenv("SWARM_TEST_QUICK")) return;
  setrlimit(RLIMIT_CORE, &(struct rlimit){0, 0}); // a test that is ended here leaves nothing on the disk
  struct sigaction to = {.sa_handler = refused};
  sigaction(SIGSYS, &to, 0);
  struct sock_filter rules[] = {
      BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
      BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_execve, 3, 0),
      BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_execveat, 2, 0),
      BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_socket, 1, 0),
      BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
      BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_TRAP),
  };
  struct sock_fprog all = {sizeof rules / sizeof *rules, rules};
  if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) || prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &all)) _exit(98);
}
