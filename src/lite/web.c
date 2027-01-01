/* curl for web.blood and OpenSSL for sign.blood. An answer is given as a number, which is its address. */
#include <curl/curl.h>
#include <openssl/err.h>
#include <openssl/evp.h>
#include <openssl/pem.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#define CONNECTS_S 15L
#define REDIRECTS 5L

struct text { char *at; size_t size, room; };
struct answer { int32_t code; int64_t status; struct text headers, body; size_t keeps; char why[CURL_ERROR_SIZE]; };
#define ANSWER(number) ((struct answer *)(uintptr_t)(number))

static pthread_once_t once = PTHREAD_ONCE_INIT;
static void begin(void) { curl_global_init(CURL_GLOBAL_DEFAULT); }

static bool add(struct text *to, const char *from, size_t size) {
  if (to->room - to->size < size) {
    size_t room = to->room ? to->room : 4096;
    while (room - to->size < size) room *= 2;
    char *at = realloc(to->at, room);
    if (!at) return false;
    to->at = at;
    to->room = room;
  }
  memcpy(to->at + to->size, from, size);
  to->size += size;
  return true;
}

static size_t on_body(char *from, size_t one, size_t many, void *to) {
  struct answer *a = to;
  if (!add(&a->body, from, one * many)) return 0;
  if (a->keeps && a->body.size / 2 >= a->keeps) { /* twice as much, so that not every piece moves all of it */
    memmove(a->body.at, a->body.at + a->body.size - a->keeps, a->keeps);
    a->body.size = a->keeps;
  }
  return one * many;
}

/* Only those of the last answer count, not of a redirect before it. */
static size_t on_header(char *from, size_t one, size_t many, void *to) {
  struct answer *a = to;
  size_t size = one * many;
  if (size >= 5 && memcmp(from, "HTTP/", 5) == 0) {
    a->headers.size = 0;
    return size;
  }
  return add(&a->headers, from, size) ? size : 0;
}

/* The headers follow each other, each with a zero byte at its end. */
static struct curl_slist *listed(const uint8_t *headers, size_t size, bool *whole) {
  struct curl_slist *list = 0;
  *whole = true;
  for (size_t at = 0; at < size; at += strlen((const char *)headers + at) + 1) {
    struct curl_slist *longer = curl_slist_append(list, (const char *)headers + at);
    if (!longer) {
      *whole = false;
      break;
    }
    list = longer;
  }
  return list;
}

/* `keeps`: at least so many bytes of the end of the body, or 0 for all of it. 0 when there is no memory. Else `lite_forget` has to follow, whatever the code is. */
uint64_t lite_ask(const char *method, const char *url, const uint8_t *headers, size_t headers_size, const uint8_t *body,
                  size_t body_size, bool with_body, const char *authorities, int64_t seconds,
                  uint64_t keeps) {
  struct answer *a = calloc(1, sizeof *a);
  if (!a) return 0;
  a->keeps = keeps;
  pthread_once(&once, begin);
  CURL *c = curl_easy_init();
  bool whole;
  struct curl_slist *list = listed(headers, headers_size, &whole);
  if (!c || !whole) {
    a->code = CURLE_OUT_OF_MEMORY;
    goto end;
  }
  CURLcode bad = CURLE_OK;
#define SET(option, value) bad = bad ? bad : curl_easy_setopt(c, option, value)
  SET(CURLOPT_ERRORBUFFER, a->why);
  SET(CURLOPT_NOSIGNAL, 1L);
  SET(CURLOPT_URL, url);
  SET(CURLOPT_PROTOCOLS_STR, "http,https");
  /* nothing that was encrypted goes on without it */
  SET(CURLOPT_REDIR_PROTOCOLS_STR, strncasecmp(url, "https:", 6) == 0 ? "https" : "http,https");
  SET(CURLOPT_FOLLOWLOCATION, (long)CURLFOLLOW_OBEYCODE);
  SET(CURLOPT_MAXREDIRS, REDIRECTS);
  SET(CURLOPT_HTTPHEADER, list); /* curl keeps `Authorization` to the host that it's for */
  SET(CURLOPT_SUPPRESS_CONNECT_HEADERS, 1L);
  if (strcmp(method, "HEAD") == 0) {
    SET(CURLOPT_NOBODY, 1L);
  } else {
    if (with_body) {
      SET(CURLOPT_POSTFIELDSIZE_LARGE, (curl_off_t)body_size);
      SET(CURLOPT_POSTFIELDS, body_size ? (const char *)body : "");
    }
    SET(CURLOPT_CUSTOMREQUEST, method);
  }
  SET(CURLOPT_SSL_VERIFYPEER, 1L);
  SET(CURLOPT_SSL_VERIFYHOST, 2L);
  SET(CURLOPT_SSLVERSION, (long)CURL_SSLVERSION_TLSv1_2);
  SET(CURLOPT_CAINFO, authorities);
  SET(CURLOPT_PROXY_CAINFO, authorities);
  SET(CURLOPT_CONNECTTIMEOUT, seconds < CONNECTS_S ? (long)seconds : CONNECTS_S);
  SET(CURLOPT_TIMEOUT, (long)seconds);
  SET(CURLOPT_WRITEFUNCTION, on_body);
  SET(CURLOPT_WRITEDATA, a);
  SET(CURLOPT_HEADERFUNCTION, on_header);
  SET(CURLOPT_HEADERDATA, a);
#undef SET
  a->code = bad ? bad : curl_easy_perform(c);
  long status = 0;
  if (a->code == CURLE_OK) curl_easy_getinfo(c, CURLINFO_RESPONSE_CODE, &status);
  a->status = status;
end:
  if (a->code != CURLE_OK && !a->why[0]) strncpy(a->why, curl_easy_strerror(a->code), sizeof a->why - 1);
  curl_easy_cleanup(c);
  curl_slist_free_all(list);
  return (uint64_t)(uintptr_t)a;
}

int32_t lite_answer_code(uint64_t a) { return ANSWER(a)->code; }
int64_t lite_answer_status(uint64_t a) { return ANSWER(a)->status; }

/* 0: why there is no answer, 1: the headers, 2: the body */
static struct text part(struct answer *a, int32_t which) {
  if (which == 0) return (struct text){a->why, strlen(a->why), 0};
  return which == 1 ? a->headers : a->body;
}
uint64_t lite_answer_size(uint64_t a, int32_t which) { return part(ANSWER(a), which).size; }
void lite_answer_copy(uint64_t a, int32_t which, uint8_t *out, size_t size) {
  if (size) memcpy(out, part(ANSWER(a), which).at, size);
}

void lite_forget(uint64_t a) {
  free(ANSWER(a)->headers.at);
  free(ANSWER(a)->body.at);
  free(ANSWER(a));
}

const char *lite_web_version(void) { return curl_version(); }

/* ---- signatures ------------------------------------------------------------------------------------------------- */

/* Without this, OpenSSL asks the terminal for the password of a key. */
static int no_password(char *out, int size, int writing, void *with) { return -1; }

/* The size of the signature, or what's wrong: -1 no key can be read, -2 it isn't an RSA key, -3 it can't sign. */
int64_t lite_sign(const uint8_t *pem, size_t pem_size, const uint8_t *text, size_t text_size, uint8_t *out,
                  size_t room) {
  int64_t result = -1;
  EVP_PKEY *key = 0;
  EVP_MD_CTX *signs = 0;
  BIO *from = pem_size && pem_size <= INT32_MAX ? BIO_new_mem_buf(pem, (int)pem_size) : 0;
  if (from) key = PEM_read_bio_PrivateKey(from, 0, no_password, 0);
  if (key) {
    size_t size = room;
    result = EVP_PKEY_is_a(key, "RSA") ? -3 : -2;
    if (result == -3 && (signs = EVP_MD_CTX_new()) && EVP_DigestSignInit(signs, 0, EVP_sha256(), 0, key) > 0 &&
        EVP_DigestSign(signs, out, &size, text_size ? text : (const uint8_t *)"", text_size) > 0)
      result = (int64_t)size;
  }
  EVP_MD_CTX_free(signs);
  EVP_PKEY_free(key);
  BIO_free(from);
  ERR_clear_error();
  return result;
}
