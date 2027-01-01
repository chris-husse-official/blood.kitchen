/* SQLite for lite.blood. A connection and a statement are given as numbers, which are their addresses. */
#include <sqlite3.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define DB(number) ((sqlite3 *)(uintptr_t)(number))
#define STATEMENT(number) ((sqlite3_stmt *)(uintptr_t)(number))
#define WAITS_MS 5000 /* for a lock of another process */

enum { NOTHING_TO_RUN = -1, MORE_THAN_ONE = -2, ZERO_BYTE = -3 };

/* Room that SQLite would ask the system for again and again: 88 KB for each temporary table of a query, and a bit for
   each statement that it plans. Where that isn't enough, it asks as before. */
enum { PAGES = 256, PAGE = 4096 + 512, SMALL = 1200, SMALL_ONES = 400 };
static _Alignas(16) char pages[PAGES * PAGE];
__attribute__((constructor)) static void make_room(void) {
  sqlite3_config(SQLITE_CONFIG_PAGECACHE, pages, PAGE, PAGES);
  sqlite3_config(SQLITE_CONFIG_LOOKASIDE, SMALL, SMALL_ONES);
}

/* What every connection has. With recursive triggers, REPLACE can't remove what a trigger keeps. */
static int prepared(sqlite3 *db) {
  sqlite3_extended_result_codes(db, 1);
  sqlite3_busy_timeout(db, WAITS_MS);
  /* else a statement that was used before is planned again whenever it gets another value, because of the partial indexes */
  sqlite3_db_config(db, SQLITE_DBCONFIG_ENABLE_QPSG, 1, (int *)0);
  return sqlite3_exec(db, "PRAGMA foreign_keys = ON; PRAGMA recursive_triggers = ON", 0, 0, 0);
}

int32_t lite_open(const char *path, bool only_reads, uint64_t *out) {
  sqlite3 *db = 0;
  int how = only_reads ? SQLITE_OPEN_READONLY : SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE;
  int code = sqlite3_open_v2(path, &db, how | SQLITE_OPEN_NOMUTEX, 0);
  if (code == SQLITE_OK) code = prepared(db);
  *out = (uint64_t)(uintptr_t)db;
  return code;
}

/* Statements that were used before, so that SQLite doesn't have to plan the same one again. Each has one place, by its
   text, and gives way to another one with the same place. */
enum { PLACES = 1024 };
struct kept { sqlite3_stmt *statement; bool runs; };

static struct kept *place_of(sqlite3 *db, const char *sql, size_t size) {
  struct kept *all = sqlite3_get_clientdata(db, "kept");
  if (!all) {
    all = calloc(PLACES, sizeof *all);
    if (!all || sqlite3_set_clientdata(db, "kept", all, free) != SQLITE_OK) return 0; /* which has freed it */
  }
  uint32_t hash = 2166136261u;
  for (size_t i = 0; i < size; i++) hash = (hash ^ (uint8_t)sql[i]) * 16777619u;
  return &all[hash % PLACES];
}

int32_t lite_close(uint64_t db) {
  struct kept *all = db ? sqlite3_get_clientdata(DB(db), "kept") : 0;
  for (int i = 0; all && i < PLACES; i++) {
    if (!all[i].runs) sqlite3_finalize(all[i].statement);
    all[i].statement = 0;
  }
  return sqlite3_close_v2(DB(db));
}

int32_t lite_script(uint64_t db, const char *sql) { return sqlite3_exec(DB(db), sql, 0, 0, 0); }

/* One statement, and nothing after it but spaces and comments. */
int32_t lite_prepare(uint64_t db, const uint8_t *sql, size_t size, uint64_t *out) {
  sqlite3_stmt *first = 0, *second = 0;
  const char *rest = 0, *end = (const char *)sql + size;
  *out = 0;
  if (size > INT32_MAX) return SQLITE_TOOBIG;
  if (size && memchr(sql, 0, size)) return ZERO_BYTE; /* SQLite would leave out what follows */
  struct kept *place = place_of(DB(db), (const char *)sql, size);
  if (place && place->statement && !place->runs) {
    const char *there = sqlite3_sql(place->statement);
    if (strlen(there) == size && memcmp(there, sql, size) == 0) {
      place->runs = true;
      *out = (uint64_t)(uintptr_t)place->statement;
      return SQLITE_OK;
    }
  }
  int code = sqlite3_prepare_v2(DB(db), (const char *)sql, (int)size, &first, &rest);
  if (code != SQLITE_OK) return code;
  if (!first) return NOTHING_TO_RUN;
  if (rest && rest < end) {
    /* what follows may name a table that isn't there, which is one more statement too */
    if (sqlite3_prepare_v2(DB(db), rest, (int)(end - rest), &second, 0) != SQLITE_OK || second) {
      sqlite3_finalize(second);
      sqlite3_finalize(first);
      return MORE_THAN_ONE;
    }
  }
  *out = (uint64_t)(uintptr_t)first;
  return SQLITE_OK;
}

int32_t lite_finish(uint64_t number) {
  sqlite3_stmt *s = STATEMENT(number);
  const char *sql = s ? sqlite3_sql(s) : 0;
  struct kept *place = sql ? place_of(sqlite3_db_handle(s), sql, strlen(sql)) : 0;
  if (!place || (place->runs && place->statement != s)) return sqlite3_finalize(s);
  if (place->statement != s) sqlite3_finalize(place->statement);
  place->statement = s;
  place->runs = false;
  sqlite3_clear_bindings(s);
  return sqlite3_reset(s);
}
int32_t lite_step(uint64_t s) { return sqlite3_step(STATEMENT(s)); }
int32_t lite_wants(uint64_t s) { return sqlite3_bind_parameter_count(STATEMENT(s)); }
int32_t lite_columns(uint64_t s) { return sqlite3_column_count(STATEMENT(s)); }

int32_t lite_give_int(uint64_t s, int32_t at, int64_t value) { return sqlite3_bind_int64(STATEMENT(s), at, value); }
int32_t lite_give_real(uint64_t s, int32_t at, double value) { return sqlite3_bind_double(STATEMENT(s), at, value); }

/* Without an address, SQLite would take an empty value for NULL. */
int32_t lite_give_text(uint64_t s, int32_t at, const uint8_t *value, size_t size) {
  return sqlite3_bind_text64(STATEMENT(s), at, size ? (const char *)value : "", size, SQLITE_TRANSIENT, SQLITE_UTF8);
}
int32_t lite_give_bytes(uint64_t s, int32_t at, const uint8_t *value, size_t size) {
  return sqlite3_bind_blob64(STATEMENT(s), at, size ? (const void *)value : "", size, SQLITE_TRANSIENT);
}

int32_t lite_type(uint64_t s, int32_t at) { return sqlite3_column_type(STATEMENT(s), at); }
int64_t lite_int(uint64_t s, int32_t at) { return sqlite3_column_int64(STATEMENT(s), at); }
double lite_real(uint64_t s, int32_t at) { return sqlite3_column_double(STATEMENT(s), at); }

/* Of a text or of bytes. SQLite wants the value asked for before its size. */
static const void *value(sqlite3_stmt *s, int at) {
  if (sqlite3_column_type(s, at) == SQLITE_TEXT) return sqlite3_column_text(s, at);
  return sqlite3_column_blob(s, at);
}
uint64_t lite_size(uint64_t s, int32_t at) {
  return value(STATEMENT(s), at) ? (uint64_t)sqlite3_column_bytes(STATEMENT(s), at) : 0;
}
void lite_copy(uint64_t s, int32_t at, uint8_t *out, size_t size) {
  const void *from = value(STATEMENT(s), at);
  if (from && size) memcpy(out, from, size);
}

/* Whether triggers run. A test that puts rows of another database into this one needs none. */
int32_t lite_triggers(uint64_t db, bool on) { return sqlite3_db_config(DB(db), SQLITE_DBCONFIG_ENABLE_TRIGGER, (int)on, (int *)0); }

/* Another time than WAITS_MS. */
int32_t lite_waits(uint64_t db, int32_t ms) { return sqlite3_busy_timeout(DB(db), ms); }

/* How many rows the last statement has changed itself, without what triggers did. */
int64_t lite_changes(uint64_t db) { return sqlite3_changes64(DB(db)); }

/* Whether a text ends with the end of a statement. A semicolon can also be in a trigger, a text or a comment. */
bool lite_whole(const char *sql) { return sqlite3_complete(sql) == 1; }

int64_t lite_new_row(uint64_t db) { return sqlite3_last_insert_rowid(DB(db)); }
bool lite_in_transaction(uint64_t db) { return !sqlite3_get_autocommit(DB(db)); }

/* A database in memory with the same content. What went wrong is always told by `out`, also when it was in `from`.
   For tests: a single damaged page becomes zeros without an error, so it's no way to copy a file that has to be kept. */
int32_t lite_twin(uint64_t from, uint64_t *out) {
  sqlite3 *db = 0;
  sqlite3_int64 size = 0;
  *out = 0;
  int code = sqlite3_open_v2(":memory:", &db, SQLITE_OPEN_READWRITE | SQLITE_OPEN_NOMUTEX, 0);
  *out = (uint64_t)(uintptr_t)db;
  if (code != SQLITE_OK) return code;
  unsigned char *content = sqlite3_serialize(DB(from), "main", &size, 0);
  if (!content && size < 0) { /* not even its size could be read */
    code = sqlite3_extended_errcode(DB(from));
    if (code == SQLITE_OK) code = SQLITE_NOMEM;
    sqlite3_set_errmsg(db, code, code == SQLITE_NOMEM ? 0 : sqlite3_errmsg(DB(from)));
    return code;
  }
  if (!content && size > 0) {
    sqlite3_set_errmsg(db, SQLITE_NOMEM, "there is no memory for the content, or it can't be read");
    return SQLITE_NOMEM;
  }
  if (content && size >= 20) {
    content[18] = content[19] = 1; /* one in memory has no write-ahead log, which these two bytes would ask for */
    code = sqlite3_deserialize(db, "main", content, size, size,
                               SQLITE_DESERIALIZE_FREEONCLOSE | SQLITE_DESERIALIZE_RESIZEABLE);
  } else {
    sqlite3_free(content); /* nothing was ever written to it */
  }
  return code == SQLITE_OK ? prepared(db) : code;
}

/* Everything that is saved, also what is still in the write-ahead log, into a file that isn't there yet. What went wrong is
   told by `out`, which the caller closes. */
int32_t lite_copy_to(uint64_t from, const char *path, uint64_t *out) {
  sqlite3 *db = 0;
  int code = sqlite3_open_v2(path, &db, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE | SQLITE_OPEN_NOMUTEX, 0);
  *out = (uint64_t)(uintptr_t)db;
  if (code != SQLITE_OK) return code;
  sqlite3_extended_result_codes(db, 1);
  /* half a copy is of no use to anybody, so it needs no journal, and the caller brings it to the disk */
  code = sqlite3_exec(db, "PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF", 0, 0, 0);
  if (code != SQLITE_OK) return code;
  sqlite3_backup *copying = sqlite3_backup_init(db, "main", DB(from), "main");
  if (!copying) return sqlite3_extended_errcode(db);
  for (int waited = 0; waited <= WAITS_MS; waited += 100) {
    code = sqlite3_backup_step(copying, -1);
    if ((code & 0xff) != SQLITE_BUSY && (code & 0xff) != SQLITE_LOCKED) break;
    sqlite3_sleep(100);
  }
  int ended = sqlite3_backup_finish(copying); /* it also has what a step said, but not that others were in the way */
  if (code == SQLITE_DONE) code = ended;
  else sqlite3_set_errmsg(db, code, sqlite3_errstr(code));
  return code;
}

/* What went wrong last, as far as it fits. */
uint64_t lite_error(uint64_t db, uint8_t *out, size_t room) {
  const char *why = db ? sqlite3_errmsg(DB(db)) : "out of memory";
  size_t size = strlen(why);
  if (size > room) size = room;
  memcpy(out, why, size);
  return size;
}

const char *lite_version(void) { return sqlite3_libversion(); }
