# Maintenance and release

## Before tagging the first release

- Review the engineering derivations and rerun the suite from a clean checkout.
- Run one full pack in chat and streaming modes against a locally installed LM Studio model. Record the server and model versions, platform, the command and observed limitations. Try Ollama and llama.cpp when those backends are available.
- Verify GitHub Actions and install the built package in a clean environment. Enable private vulnerability reporting on GitHub.
- Tag the reviewed commit and publish concise release notes that identify the supported API surface and testing performed.

## After the first release

Use the tool to reproduce actual model or configuration changes, starting with the local setup that motivated it. Ask willing users to submit a before/after report or a compact reproduction, with their consent. Track confirmed compatibility issues and grade failures separately.

Review proposed pack changes against engineering equations and unit conversions. Version the pack when its scoring contract changes so older reports remain interpretable. Prioritize transport or privacy fixes and test fixtures for confirmed bugs. Add another mechanical problem family only when observed runs justify it and a reviewer can verify its solution independently.
