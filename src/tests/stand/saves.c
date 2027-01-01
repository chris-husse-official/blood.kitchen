/* Says when the project's database has saved something, and goes on once somebody has answered that. */
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>

/* What is used of SQLite, whose header is in another package. */
enum { PROFILE = 2 };
const char *sqlite3_sql(void *statement), *sqlite3_db_filename(void *db, const char *name);
int sqlite3_trace_v2(void *db, unsigned kinds, int (*told)(unsigned, void *, void *, void *), void *given);
int sqlite3_auto_extension(void (*begins)(void));

static pthread_mutex_t one_at_a_time = PTHREAD_MUTEX_INITIALIZER;
static int has_saved = -1, goes_on = -1;

static int traced(unsigned kind, void *db, void *statement, void *time) {
  (void)kind, (void)time;
  const char *sql = sqlite3_sql(statement), *file = sqlite3_db_filename(db, "main");
  if (!sql || strcmp(sql, "COMMIT") || !file || !strstr(file, "/projects/shop/swarm.db")) return 0;
  pthread_mutex_lock(&one_at_a_time);
  uint64_t number = 1;
  struct pollfd answer = {.fd = goes_on, .events = POLLIN};
  if (write(has_saved, &number, sizeof number) == sizeof number && poll(&answer, 1, -1) > 0) (void)!read(goes_on, &number, sizeof number);
  pthread_mutex_unlock(&one_at_a_time);
  return 0;
}

static int every(void *db) { return sqlite3_trace_v2(db, PROFILE, traced, db); }

/* For all databases that are opened from now on. Both are flags of `sys.Stop`. */
int32_t stand_tells(int32_t saved, int32_t goes) {
  has_saved = saved;
  goes_on = goes;
  return sqlite3_auto_extension((void (*)(void))every);
}
