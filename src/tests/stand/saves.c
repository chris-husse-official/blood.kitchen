/* Says when the project's database has saved something and in which tables, and goes on once somebody has answered that. */
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* What is used of SQLite, whose header is in another package. */
enum { PROFILE = 2 };
const char *sqlite3_sql(void *statement), *sqlite3_db_filename(void *db, const char *name);
int sqlite3_trace_v2(void *db, unsigned kinds, int (*told)(unsigned, void *, void *, void *), void *given);
int sqlite3_auto_extension(void (*begins)(void));
void *sqlite3_update_hook(void *db, void (*changed)(void *, int, const char *, const char *, long long), void *given);
long long sqlite3_total_changes64(void *db);
int sqlite3_get_autocommit(void *db);
void *sqlite3_get_clientdata(void *db, const char *name);
int sqlite3_set_clientdata(void *db, const char *name, void *data, void (*frees)(void *));

/* Tables in which something has changed: their names, with a space after each. `any`: it can be in any other too. */
struct tables { int any; size_t size; char names[2000]; };

/* What one connection hasn't saved yet. `rows`: how many rows SQLite told of. It doesn't tell of tables WITHOUT ROWID, nor of a
   DELETE without WHERE, but counts those too. `all`: what it had counted when this began. */
struct changes { long long rows, all; struct tables in; };

/* What all of them have saved since somebody was told the last time. */
static struct tables saved;
static pthread_mutex_t adding = PTHREAD_MUTEX_INITIALIZER;

static void add(struct tables *to, const char *name, size_t size) {
  for (char *at = to->names; (at = strstr(at, name)); at += size)
    if ((at == to->names || at[-1] == ' ') && at[size] == ' ') return;
  if (to->size + size + 2 > sizeof to->names) { to->any = 1; return; }
  memcpy(to->names + to->size, name, size);
  memcpy(to->names + to->size + size, " ", 2);
  to->size += size + 1;
}

static void changed(void *given, int how, const char *database, const char *table, long long row) {
  (void)how, (void)database, (void)row;
  struct changes *its = given;
  its->rows++;
  add(&its->in, table, strlen(table));
}

/* After each statement that isn't in a transaction, or that ends one. */
static void keeps(void *db) {
  struct changes *its = sqlite3_get_clientdata(db, "changes");
  long long all = sqlite3_total_changes64(db);
  if (its && !its->rows && its->all == all) return;
  pthread_mutex_lock(&adding);
  if (!its || its->rows != all - its->all || its->in.any) saved.any = 1;
  char name[2000];
  for (char *at = its ? its->in.names : ""; *at;) {
    size_t size = strchr(at, ' ') - at;
    memcpy(name, at, size);
    name[size] = 0;
    add(&saved, name, size);
    at += size + 1;
  }
  pthread_mutex_unlock(&adding);
  if (its) *its = (struct changes){.all = all};
}

static pthread_mutex_t one_at_a_time = PTHREAD_MUTEX_INITIALIZER;
static int has_saved = -1, goes_on = -1;

static int traced(unsigned kind, void *db, void *statement, void *time) {
  (void)kind, (void)time;
  const char *sql = sqlite3_sql(statement), *file = sqlite3_db_filename(db, "main");
  if (!file || !strstr(file, "/projects/shop/swarm.db")) return 0;
  if (sqlite3_get_autocommit(db)) keeps(db);
  if (!sql || strcmp(sql, "COMMIT")) return 0;
  pthread_mutex_lock(&one_at_a_time);
  uint64_t number = 1;
  struct pollfd answer = {.fd = goes_on, .events = POLLIN};
  if (write(has_saved, &number, sizeof number) == sizeof number && poll(&answer, 1, -1) > 0) (void)!read(goes_on, &number, sizeof number);
  pthread_mutex_unlock(&one_at_a_time);
  return 0;
}

static int every(void *db) {
  struct changes *its = calloc(1, sizeof *its);
  if (its && sqlite3_set_clientdata(db, "changes", its, free) == 0) sqlite3_update_hook(db, changed, its);
  return sqlite3_trace_v2(db, PROFILE, traced, db);
}

/* The names of the tables since the last time. With a `?`, it can be any. Gives their size. */
uint64_t stand_changed(uint8_t *out, size_t room) {
  pthread_mutex_lock(&adding);
  size_t size = saved.size;
  if (saved.any || size > room) {
    size = 1;
    saved.names[0] = '?';
  }
  memcpy(out, saved.names, size);
  saved = (struct tables){0};
  pthread_mutex_unlock(&adding);
  return size;
}

/* For all databases that are opened from now on. Both are flags of `sys.Stop`. */
int32_t stand_tells(int32_t saved, int32_t goes) {
  has_saved = saved;
  goes_on = goes;
  return sqlite3_auto_extension((void (*)(void))every);
}
