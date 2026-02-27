# Contributing to Speech-to-Video Samples

Thank you for your interest in contributing to the Ojin Speech-to-Video samples collection!

## Adding a New Sample

1. **Create a directory** under `samples/` with a descriptive name using kebab-case (e.g., `samples/my-new-integration/`).
2. **Include these files** at minimum:
   - `README.md` — Overview, architecture, setup, and usage instructions.
   - `.env.example` — Template for required environment variables (never commit real keys).
   - `requirements.txt` (Python) or `package.json` (Node.js) — Dependencies.
   - Source code for the sample.
3. **Follow existing conventions** — refer to `samples/hume-sts-flashhead/` as a reference implementation.
4. **Update the root `README.md`** — Add your sample to the samples table.

## Code Guidelines

- Keep samples **self-contained** — each sample should run independently.
- Use **environment variables** for all API keys and secrets.
- Include **clear logging** to help users understand the data flow.
- Add **inline comments** for non-obvious logic, especially around Ojin protocol specifics.

## Pull Request Process

1. Fork the repository and create a feature branch.
2. Ensure your sample runs end-to-end with valid credentials.
3. Verify that no API keys or secrets are committed.
4. Submit a pull request with a clear description of the sample and what it demonstrates.

## Reporting Issues

Open an issue on GitHub with:
- The sample name and version.
- Steps to reproduce.
- Expected vs. actual behavior.
- Relevant logs (redact any API keys).
