# STRATUM Phase 09 Stage A — Human Review Packet (`stratum_py_real_final_v1`)

- **Dataset ID:** `stratum_py_real_final_v1` (`133` queries across `102` distinct families, `4230` candidate versions)
- **Manifest SHA-256:** `c50909549dbb13d1d589b0bf57e1f841dbaee6d7bc1ca78350b40ff0f890fb11`
- **Queries SHA-256:** `ff1d6338cda58be145de613a8df7a5ff69c756a5fb295877b5e462f4cca854d6`
- **Corpus SHA-256:** `3351290f1e14ede6b253c818ef86fd5f4c02cc101bf11da3336531b5b5869032`
- **Absence Evidence SHA-256:** `576f935025b0fbac4882718dcbcd67d83fcfac1af755960504162d6e33b2d93a`
- **Authorship Disclosure:** Stage A queries are **AI-authored behavioral paraphrases** grounded in verbatim source excerpts. Human review by **Prayas Kar** is **PENDING** — no row has been auto-approved.
- **Stage B Gate:** Final held-out evaluation runs (`B1–B8`, `P1`, `A1–A5`) are **BLOCKED** until explicit per-row human review sign-off is recorded.

## Stratified Coverage (28 Rows)

- `val`: 4 rows (1 unchanged, 1 modified, 1 deleted/absent, 1 not-yet/absent)
- `test`: 18 rows (3 unchanged, 3 modified, 3 added, 2 moved/renamed, 3 deleted/absent, 3 not-yet/absent, 1 out-of-scope)
- `test_unseen_repo` (`pallets/itsdangerous`): 6 rows (4 hard semantic, 2 out-of-scope)

---

## Row 1 — `q9_74de57b61b81d6` (val / hard_semantic_unchanged_s2)

- **Family ID:** `f9_240dd076999a4c` | **Repo:** `encode/httpx` | **Commit (`s2`):** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Where is byte data decoded into a Python Unicode string with UTF-8 as the fallback codec while leaving existing strings untouched?
- **Proposed Gold:** `httpx/_utils.py::to_str` (`sv_c7a7d8b954add0c4e46a9a33b80f8ed7`, `L83-L84`)

```python
def to_str(value: str | bytes, encoding: str = "utf-8") -> str:
    return value if isinstance(value, str) else value.decode(encoding)
```
- **Plausible Alternates:** `httpx/_decoders.py::MultiDecoder` (L203-L225), `httpx/_decoders.py::TextDecoder` (L306-L318), `httpx/_models.py::Response._get_content_decoder` (L699-L722)
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 2 — `q9_2b54fc3e8a58d5` (val / hard_semantic_modified)

- **Family ID:** `f9_2b54fc3e8a58d5` | **Repo:** `encode/httpx` | **Commit (`s2`):** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which top-level HTTP helper yields a response incrementally without buffering the entire payload body in RAM upfront?
- **Proposed Gold:** `httpx/_api.py::stream` (`sv_d6e55754a8cca0c4670ea7959c576bfe`, `L123-L171`)

```python
@contextmanager
def stream(
    method: str,
    url: URL | str,
    *,
    params: QueryParamTypes | None = None,
    content: RequestContent | None = None,
    data: RequestData | None = None,
    files: RequestFiles | None = None,
    json: typing.Any | None = None,
```
- **Plausible Alternates:** `httpx/_content.py::UnattachedStream` (L92-L104), `httpx/_exceptions.py::StreamClosed` (L327-L335), `httpx/_transports/base.py::BaseTransport.handle_request` (L26-L59)
- **Notes:** Modified between s0 (73fd8f39a9) and s2 (6353560750).
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 3 — `q9_0921ad10e1625d` (val / temporal_deleted_absent_at_s2)

- **Family ID:** `f9_7257e342481a57` | **Repo:** `pallets/click` | **Commit (`s2`):** `433aba86a63681012bf7173a8881d3aca0ecc9e8`
- **Lexical Class:** `temporal_explicit_api` | **Answerable:** `False` | **Explicit API Ref:** `True`
- **Query Text:** Which typing protocol named _BufferedTextPagerStream requires a binary buffer attribute on a text pager stream?
- **Proposed Gold:** `[]` (no-answer at target snapshot)
- **Temporal Absence Proof (`deleted_absent_at_s2`, `verified_zero_direct_hit`):**
  - Absent snapshot (`s2` `433aba86a6`): terms `['_BufferedTextPagerStream']` → `addr_hits=[]`, `body_hits=[]`
  - Present counterpart (`s0` `6ec99f8926`): `src/click/_termui_impl.py::_BufferedTextPagerStream` (`L37-L38`)

```python
class _BufferedTextPagerStream(t.Protocol):
    buffer: t.BinaryIO
```
- **Plausible Alternates:** `src/click/_termui_impl.py::_PagerWriter` (L383-L420), `src/click/_termui_impl.py::_PagerWriter.__getattr__` (L419-L420), `src/click/_termui_impl.py::_PagerWriter.__init__` (L397-L399)
- **Notes:** Absent at s2 (verified_zero_direct_hit). Removed before s2 during pager stream refactor.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 4 — `q9_74b7ee59e6b12b` (val / temporal_not_yet_absent_at_s0)

- **Family ID:** `f9_a969ffbd0d569d` | **Repo:** `pallets/click` | **Commit (`s0`):** `6ec99f89261b32f8a50848786eca055e1967659f`
- **Lexical Class:** `temporal_explicit_api` | **Answerable:** `False` | **Explicit API Ref:** `True`
- **Query Text:** Which Option method introduced for Click 8.6 warns callers about an explicit parameter name that Click 9.0 will normalize differently?
- **Proposed Gold:** `[]` (no-answer at target snapshot)
- **Temporal Absence Proof (`not_yet_introduced_at_s0`, `verified_zero_direct_hit`):**
  - Absent snapshot (`s0` `6ec99f8926`): terms `['_check_name_is_normalized']` → `addr_hits=[]`, `body_hits=[]`
  - Present counterpart (`s2` `433aba86a6`): `src/click/core.py::Option._check_name_is_normalized` (`L3826-L3844`)

```python
def _check_name_is_normalized(self, name: str, decls: cabc.Sequence[str]) -> None:
        """Warn about an explicit name Click 9.0 will spell differently.

        .. versionadded:: 8.6.0
        """
        normalized = name.lower()

        if normalized == name:
            return
```
- **Plausible Alternates:** `src/click/_termui_impl.py::ProgressBar.update` (L324-L348), `src/click/_textwrap.py::TextWrapper` (L38-L188), `src/click/core.py::Argument` (L3545-L3657)
- **Notes:** Absent at s0 (verified_zero_direct_hit). Marked versionadded 8.6.0; absent at s0.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 5 — `q9_186394c1eb603f` (test / hard_semantic_unchanged_s2)

- **Family ID:** `f9_c3a642efcf130f` | **Repo:** `encode/httpx` | **Commit (`s2`):** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which low-level conversion routine encodes Unicode text into raw octets while passing existing byte sequences straight through?
- **Proposed Gold:** `httpx/_utils.py::to_bytes` (`sv_883c88ac540691db76fd3f0bc4b75b98`, `L79-L80`)

```python
def to_bytes(value: str | bytes, encoding: str = "utf-8") -> bytes:
    return value.encode(encoding) if isinstance(value, str) else value
```
- **Plausible Alternates:** `httpx/_models.py::Response.aiter_bytes` (L982-L1005), `httpx/_models.py::Response.iter_bytes` (L884-L905), `httpx/_api.py::request` (L39-L120)
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 6 — `q9_2e95414c6b4969` (test / hard_semantic_unchanged_s2)

- **Family ID:** `f9_93097b92d4b151` | **Repo:** `encode/httpx` | **Commit (`s2`):** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which coroutine tears down pooled asynchronous connections and proxy resources when shutting down an HTTP session?
- **Proposed Gold:** `httpx/_client.py::AsyncClient.aclose` (`sv_e8025a1c5b1e78e88f0a3c0fed535cd5`, `L1978-L1988`)

```python
async def aclose(self) -> None:
        """
        Close transport and proxies.
        """
        if self._state != ClientState.CLOSED:
            self._state = ClientState.CLOSED

            await self._transport.aclose()
            for proxy in self._mounts.values():
                if proxy is not None:
```
- **Plausible Alternates:** `httpx/_transports/base.py::AsyncBaseTransport.aclose` (L85-L86), `httpx/_transports/default.py::AsyncHTTPTransport.aclose` (L405-L406), `httpx/_transports/default.py::AsyncResponseStream.aclose` (L274-L276)
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 7 — `q9_6d42ca5fb36ef2` (test / hard_semantic_unchanged_s2)

- **Family ID:** `f9_83e25f01ce9724` | **Repo:** `encode/httpx` | **Commit (`s2`):** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which numeric status check identifies 4xx HTTP responses indicating a problem with the caller request?
- **Proposed Gold:** `httpx/_status_codes.py::codes.is_client_error` (`sv_3780b5c8df8ebf3677022b012afad271`, `L66-L71`)

```python
@classmethod
    def is_client_error(cls, value: int) -> bool:
        """
        Returns `True` for 4xx status codes, `False` otherwise.
        """
        return 400 <= value <= 499
```
- **Plausible Alternates:** `httpx/_exceptions.py::HTTPError` (L74-L104), `httpx/_exceptions.py::HTTPStatusError` (L258-L268), `httpx/_exceptions.py::HTTPStatusError.__init__` (L265-L268)
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 8 — `q9_86082b51d55a8a` (test / hard_semantic_modified)

- **Family ID:** `f9_86082b51d55a8a` | **Repo:** `encode/httpx` | **Commit (`s2`):** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which response decompression component unpacks RFC 8878 compressed HTTP bodies when the optional codec package is installed?
- **Proposed Gold:** `httpx/_decoders.py::ZStandardDecoder` (`sv_87d12c5fd76ac8a57f399160ebbf7857`, `L161-L200`)

```python
class ZStandardDecoder(ContentDecoder):
    """
    Handle 'zstd' RFC 8878 decoding.

    Requires `pip install zstandard`.
    Can be installed as a dependency of httpx using `pip install httpx[zstd]`.
    """

    # inspired by the ZstdDecoder implementation in urllib3
    def __init__(self) -> None:
```
- **Plausible Alternates:** `httpx/_models.py::Response.aiter_bytes` (L982-L1005), `httpx/_models.py::Response.iter_bytes` (L884-L905), `httpx/_decoders.py` (L1-L393)
- **Notes:** Modified between s0 (f603de1988) and s2 (61e244ea8a).
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 9 — `q9_abe0198ebf848c` (test / hard_semantic_modified)

- **Family ID:** `f9_abe0198ebf848c` | **Repo:** `encode/httpx` | **Commit (`s2`):** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which factory helper builds a configured TLS verification object honoring environment trust stores and client certificates?
- **Proposed Gold:** `httpx/_config.py::create_ssl_context` (`sv_8c05b0cd2780616b558c34ed41407d42`, `L23-L69`)

```python
def create_ssl_context(
    verify: ssl.SSLContext | str | bool = True,
    cert: CertTypes | None = None,
    trust_env: bool = True,
) -> ssl.SSLContext:
    import ssl
    import warnings

    import certifi
```
- **Plausible Alternates:** `httpx/_client.py::BaseClient._redirect_method` (L494-L515), `httpx/_main.py::format_certificate` (L194-L209)
- **Notes:** Modified between s0 (2c670082d4) and s2 (9be7e17a2e).
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 10 — `q9_f0388906dcdf64` (test / hard_semantic_modified)

- **Family ID:** `f9_f0388906dcdf64` | **Repo:** `encode/httpx` | **Commit (`s2`):** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which module-level convenience wrapper dispatches a single-shot HTTP capability discovery request for CORS or allowed verbs?
- **Proposed Gold:** `httpx/_api.py::options` (`sv_62e28c2a92376693ac39be614cfea305`, `L210-L243`)

```python
def options(
    url: URL | str,
    *,
    params: QueryParamTypes | None = None,
    headers: HeaderTypes | None = None,
    cookies: CookieTypes | None = None,
    auth: AuthTypes | None = None,
    proxy: ProxyTypes | None = None,
    follow_redirects: bool = False,
    verify: ssl.SSLContext | str | bool = True,
```
- **Plausible Alternates:** `httpx/_api.py::request` (L39-L120), `httpx/_client.py::AsyncClient.options` (L1780-L1807), `httpx/_client.py::Client.options` (L1065-L1092)
- **Notes:** Modified between s0 (ada2cc86dc) and s2 (ca9fc04d52).
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 11 — `q9_72903a136e1211` (test / hard_semantic_added)

- **Family ID:** `f9_72903a136e1211` | **Repo:** `encode/httpx` | **Commit (`s2`):** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which deprecated URL property emits a four-item byte tuple containing scheme, host, port number, and target path?
- **Proposed Gold:** `httpx/_urls.py::URL.raw` (`sv_27df079563c990fd2fd38654115b897d`, `L403-L417`)

```python
@property
    def raw(self) -> tuple[bytes, bytes, int, bytes]:  # pragma: nocover
        import collections
        import warnings

        warnings.warn("URL.raw is deprecated.")
        RawURL = collections.namedtuple(
            "RawURL", ["raw_scheme", "raw_host", "port", "raw_path"]
        )
        return RawURL(
```
- **Plausible Alternates:** `httpx/_api.py::request` (L39-L120), `httpx/_urls.py::URL` (L15-L417), `httpx/_auth.py::Auth` (L22-L110)
- **Notes:** New lineage absent from s0, introduced by s2.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 12 — `q9_1df4a5a93310e4` (test / hard_semantic_added)

- **Family ID:** `f9_1df4a5a93310e4` | **Repo:** `pallets/click` | **Commit (`s2`):** `433aba86a63681012bf7173a8881d3aca0ecc9e8`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which option setup routine selects the final converter class after considering explicit hints, flag values, and counting switches?
- **Proposed Gold:** `src/click/core.py::Option._pick_type` (`sv_beb28bd4c323b39bdaf07d06f9c3fa6c`, `L3677-L3714`)

```python
def _pick_type(
        self,
        type_arg: t.Any,
        flag_value: t.Any,
        count: bool,
        is_flag: bool,
    ) -> types.ParamType[t.Any]:
        """Pick the final :class:`ParamType` for this option.

        :meth:`Parameter.__init__` already stored ``self.type`` from the explicit
```
- **Plausible Alternates:** `src/click/types.py::File` (L886-L1014), `src/click/types.py::File.resolve_lazy_flag` (L946-L953), `src/click/types.py::Tuple` (L1229-L1279)
- **Notes:** New lineage absent from s0, introduced by s2.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 13 — `q9_55a574b856577b` (test / hard_semantic_added)

- **Family ID:** `f9_55a574b856577b` | **Repo:** `pallets/click` | **Commit (`s2`):** `433aba86a63681012bf7173a8881d3aca0ecc9e8`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which final option setup check rejects incompatible combinations of keyword arguments such as conflicting prompt or deprecation settings?
- **Proposed Gold:** `src/click/core.py::Option._validate` (`sv_00d3e10bead3d92051034e6065869a32`, `L3740-L3760`)

```python
def _validate(self, prompt: bool | str, deprecated: bool | str) -> None:
        """Raise :class:`TypeError` / :class:`ValueError` on illegal kwarg combinations.

        Called once, after every other attribute has been assigned, so each check can
        read the final state.
        """
        if not __debug__:
            return
        if deprecated and prompt:
            raise ValueError("`deprecated` options cannot use `prompt`.")
```
- **Plausible Alternates:** `src/click/core.py::Parameter.type_cast_value` (L3093-L3147), `src/click/types.py::ParamType` (L65-L239), `src/click/types.py::Path` (L1030-L1222)
- **Notes:** New lineage absent from s0, introduced by s2.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 14 — `q9_19085c9cd186ba` (test / hard_semantic_moved_or_renamed)

- **Family ID:** `f9_19085c9cd186ba` | **Repo:** `encode/httpx` | **Commit (`s2`):** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which redirect guard checks whether a hop upgrades an identical host from plain HTTP to encrypted HTTPS?
- **Proposed Gold:** `httpx/_client.py::_is_https_redirect` (`sv_c9ad48bb47cd3ea7b9dfc85d2d4e2141`, `L62-L74`)

```python
def _is_https_redirect(url: URL, location: URL) -> bool:
    """
    Return 'True' if 'location' is a HTTPS upgrade of 'url'
    """
    if url.host != location.host:
        return False

    return (
        url.scheme == "http"
        and _port_or_default(url) == 80
```
- **Plausible Alternates:** `httpx/_client.py::AsyncClient` (L1307-L2019), `httpx/_client.py::Client` (L594-L1304), `httpx/_urlparse.py::validate_path` (L422-L444)
- **Notes:** Same lineage ln_ccb7eec9f5194adc642fb2b547570141 renamed/moved from s0 `httpx/_utils.py::is_https_redirect` to s2 `httpx/_client.py::_is_https_redirect`.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 15 — `q9_2d797114c1d649` (test / hard_semantic_moved_or_renamed)

- **Family ID:** `f9_2d797114c1d649` | **Repo:** `encode/httpx` | **Commit (`s2`):** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which HTTP model helper extracts the declared text encoding from a media-type header without relying on the removed stdlib cgi module?
- **Proposed Gold:** `httpx/_models.py::_parse_content_type_charset` (`sv_97b1ecabff274c99cab48e04f7d511fe`, `L85-L90`)

```python
def _parse_content_type_charset(content_type: str) -> str | None:
    # We used to use `cgi.parse_header()` here, but `cgi` became a dead battery.
    # See: https://peps.python.org/pep-0594/#cgi
    msg = email.message.Message()
    msg["content-type"] = content_type
    return msg.get_content_charset(failobj=None)
```
- **Plausible Alternates:** `httpx/_models.py::Response.charset_encoding` (L688-L697)
- **Notes:** Same lineage ln_c21716b6564f89f9ab718785109ede66 renamed/moved from s0 `httpx/_utils.py::parse_content_type_charset` to s2 `httpx/_models.py::_parse_content_type_charset`.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 16 — `q9_5bc7ff438e87cc` (test / temporal_deleted_absent_at_s2)

- **Family ID:** `f9_961407b7e2c736` | **Repo:** `encode/httpx` | **Commit (`s2`):** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Lexical Class:** `temporal_explicit_api` | **Answerable:** `False` | **Explicit API Ref:** `True`
- **Query Text:** Where is httpx's custom SSLContext subclass defined inside the configuration module?
- **Proposed Gold:** `[]` (no-answer at target snapshot)
- **Temporal Absence Proof (`deleted_absent_at_s2`, `verified_replaced_with_distinct_contract`):**
  - Absent snapshot (`s2` `e347fb5e93`): terms `['class SSLContext', 'httpx/_config.py::SSLContext']` → `addr_hits=[]`, `body_hits=[]`
  - Present counterpart (`s0` `6212e8fa3b`): `httpx/_config.py::SSLContext` (`L73-L121`)

```python
class SSLContext(ssl.SSLContext):
    def __init__(
        self,
        verify: bool = True,
    ) -> None:
        import certifi

        # ssl.SSLContext sets OP_NO_SSLv2, OP_NO_SSLv3, OP_NO_COMPRESSION,
        # OP_CIPHER_SERVER_PREFERENCE, OP_SINGLE_DH_USE and OP_SINGLE_ECDH_USE
        # by default. (from `ssl.create_default_context`)
```
- **Plausible Alternates:** `httpx/_config.py::create_ssl_context` (L23-L69)
- **Notes:** Absent at s2 (verified_replaced_with_distinct_contract). Custom httpx SSLContext subclass removed by s2; create_ssl_context returns stdlib ssl.SSLContext instead.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 17 — `q9_18476e009402ea` (test / temporal_deleted_absent_at_s2)

- **Family ID:** `f9_ec6aff23c8bbb6` | **Repo:** `pallets/click` | **Commit (`s2`):** `433aba86a63681012bf7173a8881d3aca0ecc9e8`
- **Lexical Class:** `temporal_explicit_api` | **Answerable:** `False` | **Explicit API Ref:** `True`
- **Query Text:** Where is Click's optparse-modeled internal parser class _OptionParser located?
- **Proposed Gold:** `[]` (no-answer at target snapshot)
- **Temporal Absence Proof (`deleted_absent_at_s2`, `verified_zero_direct_hit`):**
  - Absent snapshot (`s2` `433aba86a6`): terms `['_OptionParser']` → `addr_hits=[]`, `body_hits=[]`
  - Present counterpart (`s0` `6ec99f8926`): `src/click/parser.py::_OptionParser` (`L224-L500`)

```python
class _OptionParser:
    """The option parser is an internal class that is ultimately used to
    parse options and arguments.  It's modelled after optparse and brings
    a similar but vastly simplified API.  It should generally not be used
    directly as the high level Click classes wrap it for you.

    It's not nearly as extensible as optparse or argparse as it does not
    implement features that are implemented on a higher level (such as
    types or defaults).
```
- **Plausible Alternates:** `src/click/core.py::Option._infer_flag_kind` (L3644-L3675), `src/click/_base_utils.py::_split_opt` (L7-L14), `src/click/_termui_impl.py::ProgressBar.update` (L318-L342)
- **Notes:** Absent at s2 (verified_zero_direct_hit). Entire src/click/parser.py module removed by s2 and replaced with stateless Command._scan_tokens.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 18 — `q9_8479e938bcf9e5` (test / temporal_deleted_absent_at_s2)

- **Family ID:** `f9_789b6225f2c370` | **Repo:** `pallets/click` | **Commit (`s2`):** `433aba86a63681012bf7173a8881d3aca0ecc9e8`
- **Lexical Class:** `temporal_explicit_api` | **Answerable:** `False` | **Explicit API Ref:** `True`
- **Query Text:** Where is the get_text_stream helper that returns a wrapped stdin, stdout, or stderr text IO stream with encoding control?
- **Proposed Gold:** `[]` (no-answer at target snapshot)
- **Temporal Absence Proof (`deleted_absent_at_s2`, `verified_zero_direct_hit`):**
  - Absent snapshot (`s2` `433aba86a6`): terms `['get_text_stream']` → `addr_hits=[]`, `body_hits=[]`
  - Present counterpart (`s0` `6ec99f8926`): `src/click/utils.py::get_text_stream` (`L355-L373`)

```python
def get_text_stream(
    name: t.Literal["stdin", "stdout", "stderr"],
    encoding: str | None = None,
    errors: str | None = "strict",
) -> t.TextIO:
    """Returns a system stream for text processing.  This usually returns
    a wrapped stream around a binary stream returned from
    :func:`get_binary_stream` but it also can take shortcuts for already
    correctly configured streams.
```
- **Plausible Alternates:** `src/click/utils.py::_get_binary_stream` (L332-L343), `src/click/testing.py::CliRunner` (L341-L782), `src/click/testing.py::CliRunner.isolation._patched_pdb_init` (L554-L589)
- **Notes:** Absent at s2 (verified_zero_direct_hit). Removed from src/click/utils.py by s2; distinct from _compat.get_text_stdin/stdout/stderr.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 19 — `q9_483a2b7008171f` (test / temporal_not_yet_absent_at_s0)

- **Family ID:** `f9_09452ede1f5800` | **Repo:** `pallets/click` | **Commit (`s0`):** `6ec99f89261b32f8a50848786eca055e1967659f`
- **Lexical Class:** `temporal_behavioral` | **Answerable:** `False` | **Explicit API Ref:** `False`
- **Query Text:** Which terminal helper inspects both the LESS environment variable and command arguments to detect raw ANSI control-character mode?
- **Proposed Gold:** `[]` (no-answer at target snapshot)
- **Temporal Absence Proof (`not_yet_introduced_at_s0`, `verified_zero_direct_hit`):**
  - Absent snapshot (`s0` `6ec99f8926`): terms `['_less_uses_raw_mode']` → `addr_hits=[]`, `body_hits=[]`
  - Present counterpart (`s2` `433aba86a6`): `src/click/_termui_impl.py::_less_uses_raw_mode` (`L518-L543`)

```python
def _less_uses_raw_mode(less_env: str, cmd_params: list[str]) -> bool:
    """Detect a raw-control-characters request in a ``less`` invocation.

    Parses the tokens of the ``LESS`` environment variable and the command
    line: only short-option clusters (``-R``, ``-rX``, ``-XrY``) and the
    ``--raw-control-chars`` long option request raw mode. Filenames and
    long-option values may carry the letter ``r`` without being such a
    request.
    """
    try:
```
- **Plausible Alternates:** `src/click/_termui_impl.py::_pipepager` (L469-L576), `src/click/_termui_impl.py::get_pager_file` (L431-L466), `src/click/termui.py::echo_via_pager` (L309-L341)
- **Notes:** Absent at s0 (verified_zero_direct_hit). Absent at s0; added before s2.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 20 — `q9_c320d71379768e` (test / temporal_not_yet_absent_at_s0)

- **Family ID:** `f9_45cbe28683f818` | **Repo:** `pallets/click` | **Commit (`s0`):** `6ec99f89261b32f8a50848786eca055e1967659f`
- **Lexical Class:** `temporal_behavioral` | **Answerable:** `False` | **Explicit API Ref:** `False`
- **Query Text:** Which decorator adds a customizable --version CLI flag whose printed string is generated by a user-supplied callback function?
- **Proposed Gold:** `[]` (no-answer at target snapshot)
- **Temporal Absence Proof (`not_yet_introduced_at_s0`, `verified_zero_direct_hit`):**
  - Absent snapshot (`s0` `6ec99f8926`): terms `['custom_version_option']` → `addr_hits=[]`, `body_hits=[]`
  - Present counterpart (`s2` `433aba86a6`): `src/click/decorators.py::custom_version_option` (`L555-L594`)

```python
def custom_version_option(
    callback: t.Callable[[Context], str],
    *param_decls: str,
    **kwargs: t.Any,
) -> t.Callable[[FC], FC]:
    """Add a ``--version`` option whose output is produced by ``callback``.

    This is the customizable companion to :func:`version_option`. Where
    :func:`version_option` is intentionally limited to a fixed message and
    a small set of values, this option calls ``callback`` to build the
```
- **Plausible Alternates:** `src/click/decorators.py::version_option.callback` (L491-L538), `src/click/core.py::Group.result_callback.decorator` (L1873-L1885), `src/click/core.py::Group.result_callback.decorator.function` (L1880-L1882)
- **Notes:** Absent at s0 (verified_zero_direct_hit). Did not exist at s0; added as companion to version_option before s2.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 21 — `q9_cceb50d0ef9e08` (test / temporal_not_yet_absent_at_s0)

- **Family ID:** `f9_5fcce6bed5bcc8` | **Repo:** `pallets/click` | **Commit (`s0`):** `6ec99f89261b32f8a50848786eca055e1967659f`
- **Lexical Class:** `temporal_behavioral` | **Answerable:** `False` | **Explicit API Ref:** `False`
- **Query Text:** Where is the shell completion adapter implementing tab completion support for PowerShell and pwsh?
- **Proposed Gold:** `[]` (no-answer at target snapshot)
- **Temporal Absence Proof (`not_yet_introduced_at_s0`, `verified_zero_direct_hit`):**
  - Absent snapshot (`s0` `6ec99f8926`): terms `['PowerShellComplete', 'powershell', 'pwsh']` → `addr_hits=[]`, `body_hits=[]`
  - Present counterpart (`s2` `433aba86a6`): `src/click/shell_completion.py::PowerShellComplete` (`L516-L547`)

```python
class PowerShellComplete(ShellComplete):
    """Shell completion for PowerShell (Windows PowerShell 5.1+ and pwsh 7+).

    .. versionadded:: 8.5.0
    """

    name: t.ClassVar[str] = "powershell"
    source_template: t.ClassVar[str] = _SOURCE_POWERSHELL

    def get_completion_args(self) -> tuple[list[str], str]:
```
- **Plausible Alternates:** `src/click/shell_completion.py::BashComplete` (L327-L383), `src/click/shell_completion.py::BashComplete._check_version` (L333-L364), `src/click/shell_completion.py::BashComplete.format_completion` (L382-L383)
- **Notes:** Absent at s0 (verified_zero_direct_hit). Marked versionadded 8.5.0; zero hits anywhere in s0.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 22 — `q9_4d0e43490186ca` (test / out_of_scope_negative)

- **Family ID:** `f9_4d0e43490186ca` | **Repo:** `encode/httpx` | **Commit (`s2`):** `e347fb5e93b91f7cf63a575f595f33db8d90fe20`
- **Lexical Class:** `out_of_scope` | **Answerable:** `False` | **Explicit API Ref:** `False`
- **Query Text:** Show the Bluetooth Low Energy GATT characteristic pairing state machine.
- **Proposed Gold:** `[]` (no-answer at target snapshot)
- **Notes:** Domain-disjoint negative verified outside repository scope.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 23 — `q9_01dd5b5d58aaee` (test_unseen_repo / unseen_repo_hard_semantic)

- **Family ID:** `f9_01dd5b5d58aaee` | **Repo:** `pallets/itsdangerous` | **Commit (`s0`):** `672971d66a2ef9f85151e53283113f33d642dabd`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which diagnostic deserialization method returns a validity flag alongside the decoded object even when MAC verification fails?
- **Proposed Gold:** `src/itsdangerous/serializer.py::Serializer.loads_unsafe` (`sv_463a4eb59b3a6eb72adc3050a092e256`, `L349-L365`)

```python
def loads_unsafe(
        self, s: str | bytes, salt: str | bytes | None = None
    ) -> tuple[bool, t.Any]:
        """Like :meth:`loads` but without verifying the signature. This
        is potentially very dangerous to use depending on how your
        serializer works. The return value is ``(signature_valid,
        payload)`` instead of just the payload. The first item will be a
        boolean that indicates if the signature is valid. This function
        never fails.
```
- **Plausible Alternates:** `src/itsdangerous/serializer.py::Serializer._loads_unsafe_impl` (L367-L395), `src/itsdangerous/serializer.py::Serializer.load_unsafe` (L397-L404), `src/itsdangerous/serializer.py::Serializer.loads` (L328-L343)
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 24 — `q9_0429418e2d7df0` (test_unseen_repo / unseen_repo_hard_semantic)

- **Family ID:** `f9_0429418e2d7df0` | **Repo:** `pallets/itsdangerous` | **Commit (`s0`):** `672971d66a2ef9f85151e53283113f33d642dabd`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which exception subclass represents a failed MAC check specifically on a payload carrying an embedded issue time?
- **Proposed Gold:** `src/itsdangerous/exc.py::BadTimeSignature` (`sv_fa39d29e017a5b853ee9a7710cf892cb`, `L36-L57`)

```python
class BadTimeSignature(BadSignature):
    """Raised if a time-based signature is invalid. This is a subclass
    of :class:`BadSignature`.
    """

    def __init__(
        self,
        message: str,
        payload: t.Any | None = None,
        date_signed: datetime | None = None,
```
- **Plausible Alternates:** `src/itsdangerous/exc.py::BadPayload` (L92-L106), `src/itsdangerous/exc.py::BadTimeSignature.__init__` (L41-L57), `src/itsdangerous/exc.py::SignatureExpired` (L60-L63)
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 25 — `q9_05be444c55cccd` (test_unseen_repo / unseen_repo_hard_semantic)

- **Family ID:** `f9_05be444c55cccd` | **Repo:** `pallets/itsdangerous` | **Commit (`s0`):** `672971d66a2ef9f85151e53283113f33d642dabd`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which mixin override conditionally applies zlib compression before packing data when deflation makes the serialized token shorter?
- **Proposed Gold:** `src/itsdangerous/url_safe.py::URLSafeSerializerMixin.dump_payload` (`sv_a4cf11d7341930a40580d0839aae0399`, `L55-L69`)

```python
def dump_payload(self, obj: t.Any) -> bytes:
        json = super().dump_payload(obj)
        is_compressed = False
        compressed = zlib.compress(json)

        if len(compressed) < (len(json) - 1):
            json = compressed
            is_compressed = True

        base64d = base64_encode(json)
```
- **Plausible Alternates:** `src/itsdangerous/url_safe.py::URLSafeSerializerMixin` (L15-L69), `src/itsdangerous/exc.py::BadPayload` (L92-L106), `src/itsdangerous/exc.py::BadPayload.__init__` (L101-L106)
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 26 — `q9_0ee2f4d149beab` (test_unseen_repo / unseen_repo_hard_semantic)

- **Family ID:** `f9_0ee2f4d149beab` | **Repo:** `pallets/itsdangerous` | **Commit (`s0`):** `672971d66a2ef9f85151e53283113f33d642dabd`
- **Lexical Class:** `hard_semantic_paraphrase` | **Answerable:** `True` | **Explicit API Ref:** `False`
- **Query Text:** Which normalization helper encodes Python strings into UTF-8 bytes while returning existing byte objects directly?
- **Proposed Gold:** `src/itsdangerous/encoding.py::want_bytes` (`sv_55fc49c61ce70f52f1c21be18068e700`, `L11-L17`)

```python
def want_bytes(
    s: str | bytes, encoding: str = "utf-8", errors: str = "strict"
) -> bytes:
    if isinstance(s, str):
        s = s.encode(encoding, errors)

    return s
```
- **Plausible Alternates:** `src/itsdangerous/serializer.py::Serializer.dump_payload` (L271-L276), `src/itsdangerous/encoding.py::base64_encode` (L20-L25), `src/itsdangerous/serializer.py::Serializer.load_payload` (L243-L269)
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 27 — `q9_16d8ee7d13ed36` (test_unseen_repo / out_of_scope_negative)

- **Family ID:** `f9_16d8ee7d13ed36` | **Repo:** `pallets/itsdangerous` | **Commit (`s0`):** `672971d66a2ef9f85151e53283113f33d642dabd`
- **Lexical Class:** `out_of_scope` | **Answerable:** `False` | **Explicit API Ref:** `False`
- **Query Text:** Show the GraphQL subscription resolver backed by Redis pub-sub fanout.
- **Proposed Gold:** `[]` (no-answer at target snapshot)
- **Notes:** Domain-disjoint negative verified outside repository scope.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`

## Row 28 — `q9_32e220513f741a` (test_unseen_repo / out_of_scope_negative)

- **Family ID:** `f9_32e220513f741a` | **Repo:** `pallets/itsdangerous` | **Commit (`s0`):** `672971d66a2ef9f85151e53283113f33d642dabd`
- **Lexical Class:** `out_of_scope` | **Answerable:** `False` | **Explicit API Ref:** `False`
- **Query Text:** Find the robotic inverse-kinematics solver computing six-axis joint angles.
- **Proposed Gold:** `[]` (no-answer at target snapshot)
- **Notes:** Domain-disjoint negative verified outside repository scope.
- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`
