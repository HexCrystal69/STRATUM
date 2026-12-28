# STRATUM Phase 04 Human Review Packet

- **Status:** `pending_human_review` *(Agent-generated, code-verified queries ONLY — NOT human-authored or human-reviewed until signed off below.)*
- **Dataset ID:** `stratum_py_real_v1` (`manifest_sha256`: `eff7ba0d62e43d285be79d6413bef7c4c7edbf728e649ff4f9078479308960b6`)
- **Sample count:** `20` stratified queries across seen & unseen repositories

## Review Instructions
Check each query against its exact commit SHA, relative path, line span, and docstring excerpt:
- Confirm the query is unambiguous and does **not** leak the full qualified answer address verbatim.
- Confirm the gold `symbol_version_id` is genuinely relevant at that commit.
- Record `[ ] Accept` or `[ ] Reject (reason)` and sign off.

| # | Split | Repo @ SHA | Query | Gold Address (Lines) | Origin | Decision |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `train` | `pytest-dev/pluggy@54fb4ddda7` | Find the class responsible for: script: delegate everything to a bash script | `downstream/run_downstream.py::EnvironmentScript` (L55–60) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 2 | `train` | `pytest-dev/pluggy@54fb4ddda7` | Find the class responsible for: uv-venv: create venv, install editables + optional groups/packages | `downstream/run_downstream.py::EnvironmentUv` (L36–52) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 3 | `val` | `pytest-dev/pluggy@83ecca4612` | Find the method responsible for: Register a plugin and return its name | `src/pluggy/_manager.py::PluginManager.register` (L183–254) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 4 | `val` | `pytest-dev/pluggy@83ecca4612` | Find the method responsible for: Block registrations of the given name, unregister if already registered | `src/pluggy/_manager.py::PluginManager.set_blocked` (L323–326) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 5 | `test` | `pytest-dev/pluggy@0484f3b0ac` | Find the class responsible for: Base class for all warnings emitted by pluggy | `src/pluggy/_warnings.py::PluggyWarning` (L4–7) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 6 | `test` | `pytest-dev/pluggy@0484f3b0ac` | Which Python method handles editables non empty strings behavior in the run downstream component? | `downstream/run_downstream.py::EnvironmentUv.editables_non_empty_strings` (L45–52) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 7 | `train` | `pallets/click@6ec99f8926` | Find the class responsible for: The new io interface needs more from streams than streams traditionally implement | `src/click/_compat.py::_FixupStream` (L81–147) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 8 | `train` | `pallets/click@6ec99f8926` | Find the function responsible for: A stream attribute is compatible if it is equal to the desired value or the desired value is unset and the attribute has a value | `src/click/_compat.py::_is_compat_stream_attr` (L217–223) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 9 | `val` | `pallets/click@61b69e967e` | Find the class responsible for: Wrap a pager's output stream to strip ANSI styling when colors are disabled | `src/click/_termui_impl.py::_PagerWriter` (L383–420) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 10 | `val` | `pallets/click@61b69e967e` | Find the function responsible for: Resolve a pager argv to an absolute command path and its parameters | `src/click/_termui_impl.py::_resolve_pager_command` (L423–448) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 11 | `test` | `pallets/click@433aba86a6` | Find the function responsible for: Splits an option into a prefix and a value | `src/click/_base_utils.py::_split_opt` (L7–14) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 12 | `test` | `pallets/click@433aba86a6` | Find the function responsible for: Detect a raw-control-characters request in a less invocation | `src/click/_termui_impl.py::_less_uses_raw_mode` (L518–543) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 13 | `train` | `encode/httpx@6212e8fa3b` | Which Python function handles delete behavior in the api component? | `httpx/_api.py::delete` (L441–479) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 14 | `train` | `encode/httpx@6212e8fa3b` | Which Python function handles head behavior in the api component? | `httpx/_api.py::head` (L262–300) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 15 | `val` | `encode/httpx@4fb9528c2f` | Find the method responsible for: Returns the transport instance that should be used for a given URL | `httpx/_client.py::Client._transport_for_url` (L760–769) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 16 | `val` | `encode/httpx@4fb9528c2f` | Find the method responsible for: Close transport and proxies | `httpx/_client.py::Client.close` (L1263–1273) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 17 | `test` | `encode/httpx@e347fb5e93` | Which Python class handles gzip decoder behavior in the decoders component? | `httpx/_decoders.py::GZipDecoder` (L85–105) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 18 | `test` | `encode/httpx@e347fb5e93` | Find the class responsible for: Handles incrementally reading lines from text | `httpx/_decoders.py::LineDecoder` (L321–378) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 19 | `test_unseen_repo` | `pallets/itsdangerous@672971d66a` | Find the class responsible for: Wrapper around json module that strips whitespace | `src/itsdangerous/_json.py::_CompactJSON` (L7–18) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
| 20 | `test_unseen_repo` | `pallets/itsdangerous@672971d66a` | Find the function responsible for: Base64 decode a URL-safe string of bytes or text | `src/itsdangerous/encoding.py::base64_decode` (L28–38) | `synthetic_code_verified` | `[ ] Accept / [ ] Reject` |
