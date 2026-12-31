# Mechanics Probe

Check whether a local language model gives the same engineering answer when the input units change, and whether either answer is correct.

A beam load written as **980 N** or **0.980 kN** should give the same **420 N** roller reaction. Mechanics Probe submits each version as a separate chat and checks the result against both the engineering formula and the companion reply. A model can answer both versions consistently and still get the calculation wrong.

The CLI runs on Python 3.10+ with no runtime dependencies. It targets the OpenAI-compatible interface on a local LM Studio, Ollama or llama.cpp server.

## Try the demo

The source ZIP and a checkout both include the demo.

```console
python -m tests.demo
```

The demo starts a scripted loopback server, makes one unit conversion error on purpose and compares the two reports. It requires no model or server installation. This excerpt shows the expected classifications for the synthetic fixture.

```text
beam-reaction  inconsistent -> consistent
  reference  pass -> pass
  converted  wrong_value -> pass
```

## Run against your local model

Start the local server in LM Studio’s Developer tab and load a text model. Find its API identifier with the model listing command.

```console
python -m mechanics_probe models
```

Use the exact model ID from that list. This command tests one beam-reaction pair over streaming and saves the baseline.

```console
python -m mechanics_probe run --model "MODEL_ID" --case beam-reaction --stream --out before.json
```

Change one setting and repeat the same command with `--out after.json`. The comparison runs offline.

```console
python -m mechanics_probe compare before.json after.json
```

Omit `--case` to test all four pairs, or repeat it to select several. Omit `--stream` for a regular JSON response. The request cap defaults to 384 generation tokens and the deadline defaults to 30 seconds per request. A reasoning model that runs out of budget may need a larger `--max-tokens` or `--timeout`. Use the same caps for reports you plan to compare.

| Server | Select with | Default base URL |
| --- | --- | --- |
| LM Studio | default or `--server lm-studio` | `http://127.0.0.1:1234/v1` |
| Ollama | `--server ollama` | `http://127.0.0.1:11434/v1` |
| llama.cpp | `--server llama-cpp` | `http://127.0.0.1:8080/v1` |

Pass `--base-url` instead of a preset for a different loopback port. If the server requires a bearer token, set `MECHANICS_PROBE_API_KEY` in the current environment and pass `--auth`. Use a locally available model. A model list can include entries that are unloaded or otherwise unusable for text chat, and discovery errors are reported independently from inference. [LM Studio API](https://lmstudio.ai/docs/developer/openai-compat), [Ollama API](https://docs.ollama.com/api/openai-compatibility), [llama.cpp server API](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md).

For an installed console command, use `python -m pip install .` from a virtual environment in the checkout, then use `mechanics-probe` in place of `python -m mechanics_probe`. The installer may need to fetch the build backend. Running from source needs only Python.

## Read the result

| Signal | How to interpret it |
| --- | --- |
| `pass` | The reply satisfied the JSON contract, returned the requested unit symbol and was within 0.5% of the reference value. |
| `wrong_value`, `wrong_unit` | The JSON was usable. One or both answer fields failed. |
| `invalid_answer`, `truncated`, `no_text` | The reply could not be graded under this contract. |
| `inconsistent` | Both answers used the requested unit but differed by more than 0.5% of the reference value. |
| `unavailable` | At least one variant lacked a comparable numeric answer in the requested unit. |
| `timeout`, `http_error`, `wrong_format`, `incomplete_stream` | The request or API response failed before grading. The CLI includes the HTTP status when it received one. |

Elapsed time is client-observed request time, including any model load, queueing and server buffering. For streaming, time to first text starts at the same point and ends at the first received non-whitespace answer fragment. A separate reasoning field does not count as answer text. Token counts appear only when supplied by the server. Use repeated runs with a warm model and controlled settings to investigate a performance change. A single run is a smoke test.

A JSON report keeps classifications, counts, request settings and timing. It omits model IDs, endpoint URLs, credentials, prompts, generated text, numeric replies and server error bodies. The `models` command displays IDs in the current terminal. The HTTP client accepts loopback only, skips proxies and redirects, and sends only the built-in questions. Your chosen local server controls its own logging and routing. [Report fields and exit codes](docs/method.md).

## Problem pack

| Pair | Governing relation | Input change |
| --- | --- | --- |
| Beam reaction | Moment equilibrium about the pin | m and N to cm/mm and kN |
| Shaft power | Torque times angular speed | N·m and rpm to N·cm and rev/s |
| Rigid tank | Internal energy change for an ideal gas | kg, J and K to g, kJ and °C readings |
| Pipe continuity | Equal volumetric flow in both sections | Diameter and speed unit changes |

Inspect the calculations with `python -m mechanics_probe cases --solutions`. These four fixed pairs measure unit robustness under a narrow answer contract. See the [method and scope](docs/method.md) and [contribution guide](CONTRIBUTING.md).

MIT licensed. OpenAI Codex assisted with the initial implementation, tests and documentation.
