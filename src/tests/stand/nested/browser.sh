# A suite with a browser, which gets these options. Without its own sandbox or `--no-sandbox`, Chromium doesn't start.
set -e
echo '<p id="its"></p><script>its.textContent = "drawn " + 6 * 7</script>' > page.html
chromium --headless --disable-gpu --disable-dev-shm-usage --user-data-dir=/tmp/browser "$@" --dump-dom "file://$PWD/page.html" > drawn
grep -o 'drawn 42' drawn
