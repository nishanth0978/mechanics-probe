# Evaluation method

Mechanics Probe uses fixed pairs to test input-unit invariance. Each pair describes the same physical system twice and requests the same output unit in both prompts. The reference values come from four elementary equations, with the converted inputs checked independently in the test suite. The pack is small enough to inspect in full. The version `mechanics-si-v1` fixes the prompts, pair order and scoring rules.

Each variant is a standalone chat request with temperature zero, the configured maximum output tokens and no conversation history. The backend can still produce different answers across repeated runs. Default ordering always puts the reference before the converted prompt. A cold model may make the reference request slower.

## What the checks measure

| Check | Rule |
| --- | --- |
| Structure | A single JSON object with exactly `value` and `unit`. The value must be a finite JSON number. The unit must be a string. |
| Correct value | Absolute error at or below 0.005 times the magnitude of the reference value. |
| Correct unit | The literal requested unit symbol, with the requested case and punctuation. |
| Pair consistency | Both parse in the requested unit, and their absolute difference is at or below the same tolerance used for correctness. |

For the beam example the pair tolerance is 2.1 N. Replies of 400 N and 401 N are consistent but both incorrect. Replies of 418 N and 422 N are individually correct but inconsistent as a pair. A reply of 0.420 kN fails the output contract for a question requesting N, even though the quantity can be converted. Asking for a fixed output unit isolates changes in how a model handles input units.

A length stop is recorded as `truncated`. Other abnormal stop reasons, tool or function call requests, and explicit refusals are recorded as `stopped_early`. A successful response with no visible text is `no_text`. Whitespace around the JSON is allowed. Prefaces, Markdown fences, duplicate fields and additional keys are rejected. Reasoning text supplied in its own API field is ignored by the grader. A model that places reasoning in its answer text must still satisfy the JSON contract to pass.

## API observations

The supported API surface is `GET /v1/models` and `POST /v1/chat/completions` with a single text message. The CLI proceeds with an explicitly requested model when discovery is unavailable or omits that ID. Listing success does not imply the model is loaded or chat-capable.

A stream uses UTF-8 server-sent event data with LF or CRLF line endings. A `[DONE]` marker or a finish reason followed by clean EOF can end the stream. The report distinguishes those two endings. An early EOF without either signal is `incomplete_stream`. A 405 or 501 is reported as `unsupported`. A 400 or 404 remains `http_error`, since the status alone cannot identify a rejected parameter, unknown model or missing route. Missing usage remains null. Mechanics Probe does not request usage through an optional streaming parameter.

## Report schema 1

The report contains a tool version, pack ID, mode, request timeout, token cap, discovery result and ordered case results. Per case, the two observations record transport status, HTTP status, elapsed time, grading outcome, normalized finish reason and any streaming timing or termination information. The pair records a single consistency state. Aggregate counts are derived at display time.

The compare command checks that the schema, pack, mode, case order, token cap and timeout match. It prints grading and consistency transitions, and reports elapsed or first-text deltas where both measurements were observed on successful requests. It cannot infer the identity of the model, hardware, server version or changed setting from these reports. Record those alongside your own baseline when needed.

| Exit | Meaning |
| --- | --- |
| 0 | For `run`, all selected variants passed and all pairs were consistent. For other commands, the command succeeded. |
| 1 | The run completed its API requests and found at least one grading or consistency issue. |
| 2 | At least one chat API request failed, or the command could not process its input or output. Discovery on its own is advisory during `run`. |
| 130 | The user interrupted the command. |

## Scope and related work

These introductory problems are regression fixtures. They do not measure engineering competence, validate designs or predict performance on other workloads. Equivalent-unit prompts can expose representation sensitivity without identifying the internal cause. The public fixtures are easy for a model to memorize, so results should be paired with independent cases when evaluating a model more broadly.

The design draws on metamorphic testing and numerical representation invariance. Mechanics Probe applies the idea to a small, inspectable mechanics pack and local API diagnostics. [NIST on metamorphic testing in simulation](https://csrc.nist.gov/pubs/conference/2021/06/02/metamorphic-testing-on-the-continuum-of-verificati/final), [Same Quantity, Different Answer](https://arxiv.org/abs/2609.25009).
