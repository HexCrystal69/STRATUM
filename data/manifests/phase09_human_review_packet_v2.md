# STRATUM Phase 09 Stage A — Revised Human Review Packet v2 (`stratum_py_real_final_v2`)

- **Dataset ID:** `stratum_py_real_final_v2` (`131` queries, `101` families across all splits; **`81` held-out families / `80` independent cross-repo semantic clusters**; `4,230` candidate versions)
- **Manifest v2 internal SHA-256:** `4a12fed531fb5ffdb29763b84cd2ba5a3de05d832b3708bd7e1d8a091f1675b0` (raw: `f37c9ba08d058ef92cd9e6a40160e6acc7673ac8adc5131735fbc9bfb3c28d5b`)
- **Queries v2 SHA-256:** `676e571b9846e731914f14246bc79ea4b8bffc5e74c94edc2da3d477abebf890`
- **Corpus SHA-256 (unchanged):** `3351290f1e14ede6b253c818ef86fd5f4c02cc101bf11da3336531b5b5869032`
- **Absence Evidence v2 SHA-256:** `058ab8f8585381a2097414b14f19c592088adbf031e75e6eddb407463f5920f0` (`15` verified pairs: `8` deleted + `7` not-yet-introduced)
- **Preserved v1 Packet / Template:** `8b768be3e0b35a37289259e2362cb28a3d892d7e67373d9383c9747434e5fe42` / `bcab8f55fddcd712da8cb1b5614b3fe478cbb5aded332d278572230770914538` (untouched)
- **Authorship Disclosure:** All queries are **AI-authored behavioral paraphrases** (`origin: ai_authored_stage_a`). Human review by **Prayas Kar** is **PENDING**. Stage B has **NOT** run.

## Excluded Row From v1 (Preserved in v1, Removed as Whole Family in v2)

- **v1 Row 4 (`q9_74b7ee59e6b12b`, family `f9_a969ffbd0d569d`, `val`, both `s0` & `s2` excluded):** `Option._check_name_is_normalized` overlapped `phase04_v1 [test] q_a6bac35ed0d66cf9` and `phase04_v3 [test] q3_be1993db317afa61`.

## Part A — Flagged / Adjudicated Rows (12 Active Rows)

### v1 Row 3 — `q9_0921ad10e1625d` (val / `temporal_deleted_absent_at_s2`)
- **Family:** `f9_7257e342481a57` | **Cluster:** `f9_7257e342481a57` | **Repo (`s2`):** `pallets/click` | **Commit:** `433aba86a63681012bf7173a8881d3aca0ecc9e8`
- **Query:** Which typing protocol named _BufferedTextPagerStream requires a binary buffer attribute on a text pager stream?
- **Gold:** `[]` (no-answer at target snapshot)
- **Absence Proof (`deleted_absent_at_s2`, `verified_zero_direct_hit`):** `addr_hits=[]`, `body_hits=[]` at `s2` (`433aba86a6`); counterpart `s0` `src/click/_termui_impl.py::_BufferedTextPagerStream` (`L37-L38`). Removed before s2 during pager stream refactor.
- **AI Adjudication Note (not human approval):** Explicit private protocol name in query; separated as temporal_explicit_api (0 Protocol hits in _termui_impl s2).
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 5 — `q9_186394c1eb603f` (test / `hard_semantic_unchanged_s2`)
- **Family:** `f9_c3a642efcf130f` | **Cluster:** `sc_str_to_bytes_norm` | **Repo (`s2`):** `encode/httpx` | **Commit:** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Query:** Which low-level conversion routine encodes Unicode text into raw octets while passing existing byte sequences straight through?
- **Gold:** `httpx/_utils.py::to_bytes` (`sv_883c88ac540691db76fd3f0bc4b75b98`, `L79-L80`) | **in_prior_v3_train:** `False`
```python
def to_bytes(value: str | bytes, encoding: str = "utf-8") -> bytes:
    return value.encode(encoding) if isinstance(value, str) else value
```
- **AI Adjudication Note (not human approval):** Paired cross-repo cluster `sc_str_to_bytes_norm` with Row 26 (itsdangerous::want_bytes) for clustered bootstrap.
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 11 — `q9_72903a136e1211` (test / `hard_semantic_added`)
- **Family:** `f9_72903a136e1211` | **Cluster:** `f9_72903a136e1211` | **Repo (`s2`):** `encode/httpx` | **Commit:** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Query:** Which deprecated URL property emits a four-item byte tuple containing scheme, host, port number, and target path?
- **Gold:** `httpx/_urls.py::URL.raw` (`sv_27df079563c990fd2fd38654115b897d`, `L403-L417`) | **in_prior_v3_train:** `False`
```python
@property
    def raw(self) -> tuple[bytes, bytes, int, bytes]:  # pragma: nocover
        import collections
        import warnings

        warnings.warn("URL.raw is deprecated.")
        RawURL = collections.namedtuple(
            "RawURL", ["raw_scheme", "raw_host", "port", "raw_path"]
```
- **AI Adjudication Note (not human approval):** Confirmed genuinely absent in s0 (0 URL.raw / RawURL hits); introduced in s1, present in s2.
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 12 — `q9_1df4a5a93310e4` (test / `hard_semantic_extracted_helper`)
- **Family:** `f9_1df4a5a93310e4` | **Cluster:** `f9_1df4a5a93310e4` | **Repo (`s2`):** `pallets/click` | **Commit:** `433aba86a63681012bf7173a8881d3aca0ecc9e8`
- **Query:** Which option setup routine selects the final converter class after considering explicit hints, flag values, and counting switches?
- **Gold:** `src/click/core.py::Option._pick_type` (`sv_beb28bd4c323b39bdaf07d06f9c3fa6c`, `L3677-L3714`) | **in_prior_v3_train:** `False`
```python
def _pick_type(
        self,
        type_arg: t.Any,
        flag_value: t.Any,
        count: bool,
        is_flag: bool,
    ) -> types.ParamType[t.Any]:
        """Pick the final :class:`ParamType` for this option.
```
- **AI Adjudication Note (not human approval):** Reclassified hard_semantic_added -> hard_semantic_extracted_helper (logic existed inside s0 Option.__init__).
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 13 — `q9_55a574b856577b` (test / `hard_semantic_extracted_helper`)
- **Family:** `f9_55a574b856577b` | **Cluster:** `f9_55a574b856577b` | **Repo (`s2`):** `pallets/click` | **Commit:** `433aba86a63681012bf7173a8881d3aca0ecc9e8`
- **Query:** Which final option setup check rejects incompatible combinations of keyword arguments such as conflicting prompt or deprecation settings?
- **Gold:** `src/click/core.py::Option._validate` (`sv_00d3e10bead3d92051034e6065869a32`, `L3740-L3760`) | **in_prior_v3_train:** `False`
```python
def _validate(self, prompt: bool | str, deprecated: bool | str) -> None:
        """Raise :class:`TypeError` / :class:`ValueError` on illegal kwarg combinations.

        Called once, after every other attribute has been assigned, so each check can
        read the final state.
        """
        if not __debug__:
            return
```
- **AI Adjudication Note (not human approval):** Reclassified hard_semantic_added -> hard_semantic_extracted_helper (logic existed inside s0 Option.__init__).
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 16 — `q9_5bc7ff438e87cc` (test / `temporal_deleted_absent_at_s2`)
- **Family:** `f9_961407b7e2c736` | **Cluster:** `f9_961407b7e2c736` | **Repo (`s2`):** `encode/httpx` | **Commit:** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Query:** Where is httpx's custom SSLContext subclass defined inside the configuration module?
- **Gold:** `[]` (no-answer at target snapshot)
- **Absence Proof (`deleted_absent_at_s2`, `verified_replaced_with_distinct_contract`):** `addr_hits=[]`, `body_hits=[]` at `s2` (`e347fb5e93`); counterpart `s0` `httpx/_config.py::SSLContext` (`L73-L121`). create_ssl_context replaces SSLContext subclass contract with a factory returning stdlib ssl.SSLContext.
- **AI Adjudication Note (not human approval):** Verified s0 literally declares `class SSLContext(ssl.SSLContext):`; removed in s2 (`create_ssl_context` factory replaces with stdlib contract).
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 17 — `q9_18476e009402ea` (test / `temporal_deleted_absent_at_s2`)
- **Family:** `f9_ec6aff23c8bbb6` | **Cluster:** `f9_ec6aff23c8bbb6` | **Repo (`s2`):** `pallets/click` | **Commit:** `433aba86a63681012bf7173a8881d3aca0ecc9e8`
- **Query:** Where is Click's optparse-modeled internal parser class _OptionParser located?
- **Gold:** `[]` (no-answer at target snapshot)
- **Absence Proof (`deleted_absent_at_s2`, `verified_zero_direct_hit`):** `addr_hits=[]`, `body_hits=[]` at `s2` (`433aba86a6`); counterpart `s0` `src/click/parser.py::_OptionParser` (`L224-L500`). Entire src/click/parser.py module removed by s2 and replaced with stateless Command._scan_tokens.
- **AI Adjudication Note (not human approval):** Explicit private class name in query; separated as temporal_explicit_api (src/click/parser.py removed in s2).
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 18 — `q9_8479e938bcf9e5` (test / `temporal_deleted_absent_at_s2`)
- **Family:** `f9_789b6225f2c370` | **Cluster:** `f9_789b6225f2c370` | **Repo (`s2`):** `pallets/click` | **Commit:** `433aba86a63681012bf7173a8881d3aca0ecc9e8`
- **Query:** Where is the get_text_stream helper that returns a wrapped stdin, stdout, or stderr text IO stream with encoding control?
- **Gold:** `[]` (no-answer at target snapshot)
- **Absence Proof (`deleted_absent_at_s2`, `verified_zero_direct_hit`):** `addr_hits=[]`, `body_hits=[]` at `s2` (`433aba86a6`); counterpart `s0` `src/click/utils.py::get_text_stream` (`L355-L373`). Removed from src/click/utils.py by s2; related _compat.py helpers exist (get_text_stdin, get_text_stdout, get_text_stderr, _make_text_stream) but no unified get_text_stream(name, encoding, errors) dispatcher remains. Classified strictly as temporal_explicit_api.
- **AI Adjudication Note (not human approval):** Explicit API name in query; separated as temporal_explicit_api. Related _compat helpers exist (get_text_stdin/stdout/stderr, _make_text_stream) but no unified get_text_stream(name, encoding, errors).
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 19 — `q9_483a2b7008171f` (test / `temporal_not_yet_absent_at_s0`)
- **Family:** `f9_09452ede1f5800` | **Cluster:** `f9_09452ede1f5800` | **Repo (`s0`):** `pallets/click` | **Commit:** `6ec99f89261b32f8a50848786eca055e1967659f`
- **Query:** Which terminal helper inspects both the LESS environment variable and command arguments to detect raw ANSI control-character mode?
- **Gold:** `[]` (no-answer at target snapshot)
- **Absence Proof (`not_yet_introduced_at_s0`, `verified_zero_direct_hit`):** `addr_hits=[]`, `body_hits=[]` at `s0` (`6ec99f8926`); counterpart `s2` `src/click/_termui_impl.py::_less_uses_raw_mode` (`L518-L543`). Absent at s0; added before s2.
- **AI Adjudication Note (not human approval):** Pure behavioral temporal absence: s0 _pipepager mentions LESS=-R in docstring only; zero raw-control-chars/less_env parser in s0.
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 20 — `q9_c320d71379768e` (test / `temporal_not_yet_absent_at_s0`)
- **Family:** `f9_45cbe28683f818` | **Cluster:** `f9_45cbe28683f818` | **Repo (`s0`):** `pallets/click` | **Commit:** `6ec99f89261b32f8a50848786eca055e1967659f`
- **Query:** Which decorator adds a customizable --version CLI flag whose printed string is generated by a user-supplied callback function?
- **Gold:** `[]` (no-answer at target snapshot)
- **Absence Proof (`not_yet_introduced_at_s0`, `verified_zero_direct_hit`):** `addr_hits=[]`, `body_hits=[]` at `s0` (`6ec99f8926`); counterpart `s2` `src/click/decorators.py::custom_version_option` (`L555-L594`). Did not exist at s0; added as companion to version_option before s2.
- **AI Adjudication Note (not human approval):** Pure behavioral temporal absence: s0 version_option accepts fixed version/package/message, no callback-generated output string.
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 21 — `q9_cceb50d0ef9e08` (test / `temporal_not_yet_absent_at_s0`)
- **Family:** `f9_5fcce6bed5bcc8` | **Cluster:** `f9_5fcce6bed5bcc8` | **Repo (`s0`):** `pallets/click` | **Commit:** `6ec99f89261b32f8a50848786eca055e1967659f`
- **Query:** Where is the shell completion adapter implementing tab completion support for PowerShell and pwsh?
- **Gold:** `[]` (no-answer at target snapshot)
- **Absence Proof (`not_yet_introduced_at_s0`, `verified_zero_direct_hit`):** `addr_hits=[]`, `body_hits=[]` at `s0` (`6ec99f8926`); counterpart `s2` `src/click/shell_completion.py::PowerShellComplete` (`L516-L547`). Marked versionadded 8.5.0; zero hits anywhere in s0.
- **AI Adjudication Note (not human approval):** Pure behavioral temporal absence: s0 shell_completion only has Bash/Fish/Zsh; zero powershell/pwsh hits.
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 26 — `q9_0ee2f4d149beab` (test_unseen_repo / `unseen_repo_hard_semantic`)
- **Family:** `f9_0ee2f4d149beab` | **Cluster:** `sc_str_to_bytes_norm` | **Repo (`s0`):** `pallets/itsdangerous` | **Commit:** `672971d66a2ef9f85151e53283113f33d642dabd`
- **Query:** Which normalization helper encodes Python strings into UTF-8 bytes while returning existing byte objects directly?
- **Gold:** `src/itsdangerous/encoding.py::want_bytes` (`sv_55fc49c61ce70f52f1c21be18068e700`, `L11-L17`) | **in_prior_v3_train:** `False`
```python
def want_bytes(
    s: str | bytes, encoding: str = "utf-8", errors: str = "strict"
) -> bytes:
    if isinstance(s, str):
        s = s.encode(encoding, errors)

    return s
```
- **AI Adjudication Note (not human approval):** Paired cross-repo cluster `sc_str_to_bytes_norm` with Row 5 (httpx::to_bytes) for clustered bootstrap.
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

## Part B — Clean Prima Facie Rows (15 Active Rows)

### v1 Row 1 — `q9_74de57b61b81d6` (val / `hard_semantic_unchanged_s2`)
- **Family:** `f9_240dd076999a4c` | **Cluster:** `f9_240dd076999a4c` | **Repo (`s2`):** `encode/httpx` | **Commit:** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Query:** Where is byte data decoded into a Python Unicode string with UTF-8 as the fallback codec while leaving existing strings untouched?
- **Gold:** `httpx/_utils.py::to_str` (`sv_c7a7d8b954add0c4e46a9a33b80f8ed7`, `L83-L84`) | **in_prior_v3_train:** `False`
```python
def to_str(value: str | bytes, encoding: str = "utf-8") -> str:
    return value if isinstance(value, str) else value.decode(encoding)
```
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 2 — `q9_2b54fc3e8a58d5` (val / `hard_semantic_modified`)
- **Family:** `f9_2b54fc3e8a58d5` | **Cluster:** `f9_2b54fc3e8a58d5` | **Repo (`s2`):** `encode/httpx` | **Commit:** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Query:** Which top-level HTTP helper yields a response incrementally without buffering the entire payload body in RAM upfront?
- **Gold:** `httpx/_api.py::stream` (`sv_d6e55754a8cca0c4670ea7959c576bfe`, `L123-L171`) | **in_prior_v3_train:** `True`
```python
@contextmanager
def stream(
    method: str,
    url: URL | str,
    *,
    params: QueryParamTypes | None = None,
    content: RequestContent | None = None,
    data: RequestData | None = None,
```
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 6 — `q9_2e95414c6b4969` (test / `hard_semantic_unchanged_s2`)
- **Family:** `f9_93097b92d4b151` | **Cluster:** `f9_93097b92d4b151` | **Repo (`s2`):** `encode/httpx` | **Commit:** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Query:** Which coroutine tears down pooled asynchronous connections and proxy resources when shutting down an HTTP session?
- **Gold:** `httpx/_client.py::AsyncClient.aclose` (`sv_e8025a1c5b1e78e88f0a3c0fed535cd5`, `L1978-L1988`) | **in_prior_v3_train:** `True`
```python
async def aclose(self) -> None:
        """
        Close transport and proxies.
        """
        if self._state != ClientState.CLOSED:
            self._state = ClientState.CLOSED

            await self._transport.aclose()
```
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 7 — `q9_6d42ca5fb36ef2` (test / `hard_semantic_unchanged_s2`)
- **Family:** `f9_83e25f01ce9724` | **Cluster:** `f9_83e25f01ce9724` | **Repo (`s2`):** `encode/httpx` | **Commit:** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Query:** Which numeric status check identifies 4xx HTTP responses indicating a problem with the caller request?
- **Gold:** `httpx/_status_codes.py::codes.is_client_error` (`sv_3780b5c8df8ebf3677022b012afad271`, `L66-L71`) | **in_prior_v3_train:** `False`
```python
@classmethod
    def is_client_error(cls, value: int) -> bool:
        """
        Returns `True` for 4xx status codes, `False` otherwise.
        """
        return 400 <= value <= 499
```
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 8 — `q9_86082b51d55a8a` (test / `hard_semantic_modified`)
- **Family:** `f9_86082b51d55a8a` | **Cluster:** `f9_86082b51d55a8a` | **Repo (`s2`):** `encode/httpx` | **Commit:** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Query:** Which response decompression component unpacks RFC 8878 compressed HTTP bodies when the optional codec package is installed?
- **Gold:** `httpx/_decoders.py::ZStandardDecoder` (`sv_87d12c5fd76ac8a57f399160ebbf7857`, `L161-L200`) | **in_prior_v3_train:** `False`
```python
class ZStandardDecoder(ContentDecoder):
    """
    Handle 'zstd' RFC 8878 decoding.

    Requires `pip install zstandard`.
    Can be installed as a dependency of httpx using `pip install httpx[zstd]`.
    """
```
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 9 — `q9_abe0198ebf848c` (test / `hard_semantic_modified`)
- **Family:** `f9_abe0198ebf848c` | **Cluster:** `f9_abe0198ebf848c` | **Repo (`s2`):** `encode/httpx` | **Commit:** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Query:** Which factory helper builds a configured TLS verification object honoring environment trust stores and client certificates?
- **Gold:** `httpx/_config.py::create_ssl_context` (`sv_8c05b0cd2780616b558c34ed41407d42`, `L23-L69`) | **in_prior_v3_train:** `False`
```python
def create_ssl_context(
    verify: ssl.SSLContext | str | bool = True,
    cert: CertTypes | None = None,
    trust_env: bool = True,
) -> ssl.SSLContext:
    import ssl
    import warnings
```
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 10 — `q9_f0388906dcdf64` (test / `hard_semantic_modified`)
- **Family:** `f9_f0388906dcdf64` | **Cluster:** `f9_f0388906dcdf64` | **Repo (`s2`):** `encode/httpx` | **Commit:** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Query:** Which module-level convenience wrapper dispatches a single-shot HTTP capability discovery request for CORS or allowed verbs?
- **Gold:** `httpx/_api.py::options` (`sv_62e28c2a92376693ac39be614cfea305`, `L210-L243`) | **in_prior_v3_train:** `True`
```python
def options(
    url: URL | str,
    *,
    params: QueryParamTypes | None = None,
    headers: HeaderTypes | None = None,
    cookies: CookieTypes | None = None,
    auth: AuthTypes | None = None,
    proxy: ProxyTypes | None = None,
```
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 14 — `q9_19085c9cd186ba` (test / `hard_semantic_moved_or_renamed`)
- **Family:** `f9_19085c9cd186ba` | **Cluster:** `f9_19085c9cd186ba` | **Repo (`s2`):** `encode/httpx` | **Commit:** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Query:** Which redirect guard checks whether a hop upgrades an identical host from plain HTTP to encrypted HTTPS?
- **Gold:** `httpx/_client.py::_is_https_redirect` (`sv_c9ad48bb47cd3ea7b9dfc85d2d4e2141`, `L62-L74`) | **in_prior_v3_train:** `False`
```python
def _is_https_redirect(url: URL, location: URL) -> bool:
    """
    Return 'True' if 'location' is a HTTPS upgrade of 'url'
    """
    if url.host != location.host:
        return False

    return (
```
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 15 — `q9_2d797114c1d649` (test / `hard_semantic_moved_or_renamed`)
- **Family:** `f9_2d797114c1d649` | **Cluster:** `f9_2d797114c1d649` | **Repo (`s2`):** `encode/httpx` | **Commit:** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Query:** Which HTTP model helper extracts the declared text encoding from a media-type header without relying on the removed stdlib cgi module?
- **Gold:** `httpx/_models.py::_parse_content_type_charset` (`sv_97b1ecabff274c99cab48e04f7d511fe`, `L85-L90`) | **in_prior_v3_train:** `False`
```python
def _parse_content_type_charset(content_type: str) -> str | None:
    # We used to use `cgi.parse_header()` here, but `cgi` became a dead battery.
    # See: https://peps.python.org/pep-0594/#cgi
    msg = email.message.Message()
    msg["content-type"] = content_type
    return msg.get_content_charset(failobj=None)
```
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 22 — `q9_4d0e43490186ca` (test / `out_of_scope_negative`)
- **Family:** `f9_4d0e43490186ca` | **Cluster:** `f9_4d0e43490186ca` | **Repo (`s2`):** `encode/httpx` | **Commit:** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Query:** Show the Bluetooth Low Energy GATT characteristic pairing state machine.
- **Gold:** `[]` (no-answer at target snapshot)
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 23 — `q9_01dd5b5d58aaee` (test_unseen_repo / `unseen_repo_hard_semantic`)
- **Family:** `f9_01dd5b5d58aaee` | **Cluster:** `f9_01dd5b5d58aaee` | **Repo (`s0`):** `pallets/itsdangerous` | **Commit:** `672971d66a2ef9f85151e53283113f33d642dabd`
- **Query:** Which diagnostic deserialization method returns a validity flag alongside the decoded object even when MAC verification fails?
- **Gold:** `src/itsdangerous/serializer.py::Serializer.loads_unsafe` (`sv_463a4eb59b3a6eb72adc3050a092e256`, `L349-L365`) | **in_prior_v3_train:** `False`
```python
def loads_unsafe(
        self, s: str | bytes, salt: str | bytes | None = None
    ) -> tuple[bool, t.Any]:
        """Like :meth:`loads` but without verifying the signature. This
        is potentially very dangerous to use depending on how your
        serializer works. The return value is ``(signature_valid,
        payload)`` instead of just the payload. The first item will be a
        boolean that indicates...
```
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 24 — `q9_0429418e2d7df0` (test_unseen_repo / `unseen_repo_hard_semantic`)
- **Family:** `f9_0429418e2d7df0` | **Cluster:** `f9_0429418e2d7df0` | **Repo (`s0`):** `pallets/itsdangerous` | **Commit:** `672971d66a2ef9f85151e53283113f33d642dabd`
- **Query:** Which exception subclass represents a failed MAC check specifically on a payload carrying an embedded issue time?
- **Gold:** `src/itsdangerous/exc.py::BadTimeSignature` (`sv_fa39d29e017a5b853ee9a7710cf892cb`, `L36-L57`) | **in_prior_v3_train:** `False`
```python
class BadTimeSignature(BadSignature):
    """Raised if a time-based signature is invalid. This is a subclass
    of :class:`BadSignature`.
    """

    def __init__(
        self,
        message: str,
```
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 25 — `q9_05be444c55cccd` (test_unseen_repo / `unseen_repo_hard_semantic`)
- **Family:** `f9_05be444c55cccd` | **Cluster:** `f9_05be444c55cccd` | **Repo (`s0`):** `pallets/itsdangerous` | **Commit:** `672971d66a2ef9f85151e53283113f33d642dabd`
- **Query:** Which mixin override conditionally applies zlib compression before packing data when deflation makes the serialized token shorter?
- **Gold:** `src/itsdangerous/url_safe.py::URLSafeSerializerMixin.dump_payload` (`sv_a4cf11d7341930a40580d0839aae0399`, `L55-L69`) | **in_prior_v3_train:** `False`
```python
def dump_payload(self, obj: t.Any) -> bytes:
        json = super().dump_payload(obj)
        is_compressed = False
        compressed = zlib.compress(json)

        if len(compressed) < (len(json) - 1):
            json = compressed
            is_compressed = True
```
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 27 — `q9_16d8ee7d13ed36` (test_unseen_repo / `out_of_scope_negative`)
- **Family:** `f9_16d8ee7d13ed36` | **Cluster:** `f9_16d8ee7d13ed36` | **Repo (`s0`):** `pallets/itsdangerous` | **Commit:** `672971d66a2ef9f85151e53283113f33d642dabd`
- **Query:** Show the GraphQL subscription resolver backed by Redis pub-sub fanout.
- **Gold:** `[]` (no-answer at target snapshot)
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`

### v1 Row 28 — `q9_32e220513f741a` (test_unseen_repo / `out_of_scope_negative`)
- **Family:** `f9_32e220513f741a` | **Cluster:** `f9_32e220513f741a` | **Repo (`s0`):** `pallets/itsdangerous` | **Commit:** `672971d66a2ef9f85151e53283113f33d642dabd`
- **Query:** Find the robotic inverse-kinematics solver computing six-axis joint angles.
- **Gold:** `[]` (no-answer at target snapshot)
- **AI Recommendation:** `ACCEPT` | **Human Decision:** `PENDING`
